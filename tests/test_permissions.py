"""权限模型静态检查：把第三章的权限设计变成可执行的断言。

检查四件事：变更通道不在 play 级别全局提权；基线角色的每个任务都显式
声明 become；只读核查通道只使用只读模块；控制端配置不做全局提权。
"""
import configparser
from pathlib import Path

import yaml

from conftest import ANSIBLE_DIR

TASK_CONTROL_KEYS = {
    "name", "loop", "loop_control", "register", "vars", "when", "become",
    "become_user", "become_method", "changed_when", "failed_when", "ignore_errors",
    "tags", "notify", "args", "environment", "delegate_to", "run_once",
}

READONLY_MODULES = {"include_vars", "stat", "slurp", "assert", "debug", "set_fact"}


def _load_yaml(path: Path):
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _module_names(task: dict) -> list:
    names = []
    for key in task:
        if key in TASK_CONTROL_KEYS:
            continue
        names.append(key.rsplit(".", 1)[-1])
    return names


def test_change_channel_has_no_play_level_become():
    plays = _load_yaml(ANSIBLE_DIR / "playbooks" / "site.yml")
    for play in plays:
        assert play.get("become") is not True, "变更通道不得在 play 级别全局提权"


def test_baseline_tasks_declare_become_explicitly():
    tasks = _load_yaml(ANSIBLE_DIR / "roles" / "baseline" / "tasks" / "main.yml")
    assert tasks, "基线角色任务为空"
    for task in tasks:
        assert "become" in task, f"任务未显式声明 become：{task.get('name')}"


def test_check_channel_uses_readonly_modules_only():
    plays = _load_yaml(ANSIBLE_DIR / "playbooks" / "check.yml")
    used = set()
    for play in plays:
        for task in play.get("tasks", []):
            used.update(_module_names(task))
    assert "stat" in used
    assert used <= READONLY_MODULES, f"核查通道出现非只读模块：{used - READONLY_MODULES}"


def test_control_node_config_disables_global_become():
    parser = configparser.ConfigParser()
    parser.read(ANSIBLE_DIR / "ansible.cfg", encoding="utf-8")
    assert parser.get("privilege_escalation", "become") == "False"
