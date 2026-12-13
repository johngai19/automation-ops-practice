"""失败分类检查：PLAY RECAP 解析与任务终态分类。

处置以逐主机计数为事实口径：平台报 success 但计数里有
failed 时按部分失败论；无 recap 的失败归平台层。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.failures import classify_task, parse_recap  # noqa: E402

OUTPUT_MIXED = (
    "app-01 : ok=4 changed=1 unreachable=0 failed=0 skipped=0 rescued=0 ignored=0\n"
    "db-01 : ok=2 changed=0 unreachable=1 failed=0 skipped=0 rescued=0 ignored=0\n"
)


def test_parse_recap_extracts_counts():
    per_host = parse_recap(OUTPUT_MIXED)
    assert per_host["app-01"]["changed"] == 1
    assert per_host["db-01"]["unreachable"] == 1
    assert parse_recap("") == {}
    assert parse_recap("没有计数行的输出") == {}


def test_classify_success():
    outcome = classify_task({"id": 1, "status": "success", "output": OUTPUT_MIXED.splitlines()[0]})
    assert outcome.status == "success"


def test_classify_success_with_ignored_failures_is_partial():
    output = (
        "app-01 : ok=4 changed=0 unreachable=0 failed=0 skipped=0 rescued=0 ignored=0\n"
        "app-02 : ok=1 changed=0 unreachable=0 failed=1 skipped=0 rescued=0 ignored=1\n"
    )
    outcome = classify_task({"id": 2, "status": "success", "output": output})
    assert outcome.status == "partial"
    assert outcome.failed_hosts == ["app-02"]
    assert outcome.failure_class == "partial_failure"


def test_classify_unreachable_only_partial():
    outcome = classify_task({"id": 3, "status": "error", "output": OUTPUT_MIXED})
    assert outcome.status == "partial"
    assert outcome.failure_class == "target_unreachable"


def test_classify_all_failed():
    output = "app-01 : ok=0 changed=0 unreachable=0 failed=3 skipped=0 rescued=0 ignored=0\n"
    outcome = classify_task({"id": 4, "status": "error", "output": output})
    assert outcome.status == "failed"
    assert outcome.failure_class == "task_failed"


def test_classify_error_without_recap_is_platform_error():
    outcome = classify_task(
        {"id": 5, "status": "error", "output": "exec: no command"}
    )
    assert outcome.status == "failed"
    assert outcome.failure_class == "platform_error"


def test_classify_missing_and_running():
    assert classify_task(None).status == "not_found"
    running = classify_task({"id": 6, "status": "running", "output": ""})
    assert running.status == "running"
