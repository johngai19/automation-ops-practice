"""Semaphore 导入器与审计导出检查：对内存替身 API 验证收敛与对账。

核心断言是导入的幂等性：同一定义第一次导入创建全部对象，
第二次导入不产生任何写请求；定义变更后只有对应对象被更新。
"""
import json
import sys
from pathlib import Path

import pytest

from conftest import REPO_ROOT
from semaphore_stub import StubSemaphore

sys.path.insert(0, str(REPO_ROOT / "semaphore"))

from semaphore_import.audit import export_tasks, write_jsonl  # noqa: E402
from semaphore_import.client import SemaphoreClient, SemaphoreError  # noqa: E402
from semaphore_import.importer import Importer, load_definitions  # noqa: E402

DEFINITIONS = REPO_ROOT / "semaphore" / "definitions" / "case.yml"


@pytest.fixture()
def stub():
    server = StubSemaphore().start()
    yield server
    server.stop()


@pytest.fixture()
def client(stub):
    return SemaphoreClient(stub.base_url, token="test-token")


def test_stub_rejects_requests_without_bearer(stub):
    import urllib.error
    import urllib.request

    request = urllib.request.Request(f"{stub.base_url}/api/projects")
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        urllib.request.urlopen(request, timeout=5)
    assert excinfo.value.code == 401


def test_import_creates_then_converges(stub, client):
    definitions = load_definitions(DEFINITIONS)
    importer = Importer(client)

    first = importer.apply(definitions)
    # 项目、仓库、清单各 1，环境 1，模板 3，共 7 个对象被创建
    assert len(first.created) == 7, first.created
    assert first.updated == []
    writes_after_first = stub.state.write_count
    assert writes_after_first == 7

    second = importer.apply(definitions)
    assert second.created == []
    assert second.updated == []
    assert len(second.unchanged) == 7
    assert stub.state.write_count == writes_after_first, "第二次导入不得产生写请求"


def test_import_updates_only_drifted_template(stub, client):
    definitions = load_definitions(DEFINITIONS)
    importer = Importer(client)
    importer.apply(definitions)

    changed = load_definitions(DEFINITIONS)
    changed["templates"][0]["description"] = "改动后的说明"
    report = importer.apply(changed)
    assert report.created == []
    assert report.updated == ["template:基线应用"]
    assert len(report.unchanged) == 6


def test_import_updates_drifted_environment(stub, client):
    definitions = load_definitions(DEFINITIONS)
    importer = Importer(client)
    importer.apply(definitions)

    changed = load_definitions(DEFINITIONS)
    changed["environments"][0]["json"]["env_name"] = "sandbox2"
    report = importer.apply(changed)
    assert report.updated == ["environment:sandbox"]


def test_audit_export_reconciles(stub, client, tmp_path):
    definitions = load_definitions(DEFINITIONS)
    Importer(client).apply(definitions)
    project = client.list_projects()[0]

    # 替身内预置三条任务历史：两条成功、一条失败
    stub.state.tasks[project["id"]] = [
        {"id": 3, "template_id": 11, "status": "success", "created": "2026-12-12T10:00:00Z",
         "user_name": "ops", "tpl_name": "基线应用"},
        {"id": 4, "template_id": 11, "status": "success", "created": "2026-12-12T11:00:00Z",
         "user_name": "ops", "tpl_name": "基线应用"},
        {"id": 5, "template_id": 12, "status": "error", "created": "2026-12-12T12:00:00Z",
         "user_name": "ops", "tpl_name": "基线核查"},
    ]
    result = export_tasks(client, project["id"])
    assert result.ok, result.missing_fields
    assert len(result.records) == 3
    assert result.status_counts == {"success": 2, "error": 1}
    assert [r["id"] for r in result.records] == [3, 4, 5], "导出必须按编号升序"

    out = tmp_path / "audit.jsonl"
    write_jsonl(result, out)
    lines = out.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 3
    first = json.loads(lines[0])
    assert first["template_name"] == "基线应用"
    assert first["status"] == "success"


def test_audit_flags_missing_fields(stub, client):
    definitions = load_definitions(DEFINITIONS)
    Importer(client).apply(definitions)
    project = client.list_projects()[0]
    stub.state.tasks[project["id"]] = [
        {"id": 9, "template_id": 11, "created": "2026-12-12T10:00:00Z"},  # 缺 status
    ]
    result = export_tasks(client, project["id"])
    assert not result.ok
    assert any("status" in item for item in result.missing_fields)
