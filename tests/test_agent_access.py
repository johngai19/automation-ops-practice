"""接入层检查：对内存替身 API 验证配置注入、模板读取与任务启动。

接入层是 agent 通道唯一持有平台凭据的组件，测试覆盖三件事：
配置缺项在启动期报错、任务启动与查询的往返、平台错误被翻译成
带状态的 AccessError 供失败分类使用。
"""
import json
import sys
import urllib.request
from pathlib import Path

import pytest

from conftest import REPO_ROOT
from semaphore_stub import StubSemaphore

sys.path.insert(0, str(REPO_ROOT))

from agent.access import AccessConfig, AccessError, SemaphoreAccess  # noqa: E402


@pytest.fixture()
def stub():
    server = StubSemaphore().start()
    yield server
    server.stop()


def _post(base_url, path, payload, token="test-token"):
    request = urllib.request.Request(
        base_url + path,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
    )
    request.add_header("Authorization", f"Bearer {token}")
    request.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


@pytest.fixture()
def access(stub):
    project = _post(stub.base_url, "/api/projects", {"name": "caseops"})
    _post(
        stub.base_url,
        f"/api/project/{project['id']}/templates",
        {
            "name": "基线核查",
            "playbook": "ansible/playbooks/check.yml",
            "arguments": "{}",
            "app": "ansible",
        },
    )
    config = AccessConfig(
        base_url=stub.base_url, api_token="test-token", project_id=project["id"]
    )
    return SemaphoreAccess(config)


def test_config_from_env_requires_all_items():
    with pytest.raises(AccessError):
        AccessConfig.from_env({})
    config = AccessConfig.from_env(
        {
            "OPS_AGENT_BASE_URL": "http://127.0.0.1:9999/",
            "OPS_AGENT_API_TOKEN": "t",
            "OPS_AGENT_PROJECT_ID": "7",
        }
    )
    assert config.base_url == "http://127.0.0.1:9999"
    assert config.project_id == 7


def test_list_templates_reads_platform(access):
    templates = access.list_templates()
    assert [t["name"] for t in templates] == ["基线核查"]


def test_run_template_and_get_task_roundtrip(access):
    template_id = access.list_templates()[0]["id"]
    task = access.run_template(template_id, message="agent:baseline_check")
    assert task["template_id"] == template_id
    fetched = access.get_task(task["id"])
    assert fetched["id"] == task["id"]
    assert fetched["status"] == "waiting"


def test_get_task_missing_raises(access):
    with pytest.raises(AccessError):
        access.get_task(424242)


def test_unreachable_platform_raises_access_error():
    config = AccessConfig(
        base_url="http://127.0.0.1:1", api_token="t", project_id=1, timeout=2
    )
    with pytest.raises(AccessError) as excinfo:
        SemaphoreAccess(config).list_templates()
    assert excinfo.value.endpoint.endswith("/templates")
