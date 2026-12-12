"""app_service 角色检查：结构完整、处理器接线正确、沙箱内收敛且幂等。

行为测试在本地沙箱中运行 deploy.yml：账号与服务两类系统级动作关闭，
文件类期望状态照常收敛；配置变化时处理器被通知执行（服务动作关闭时
处理器任务跳过，但通知与触发本身在输出中可查）。
"""
import json
import re
import stat
import sys
from pathlib import Path

import yaml

from conftest import ANSIBLE_DIR, run_cmd

ROLE_DIR = ANSIBLE_DIR / "roles" / "app_service"


def _load_yaml(path: Path):
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _write_local_inventory(tmp_path: Path) -> Path:
    inv = tmp_path / "inventory.ini"
    inv.write_text(
        "[app]\n"
        "localhost ansible_connection=local "
        f"ansible_python_interpreter={sys.executable}\n",
        encoding="utf-8",
    )
    return inv


def _run_deploy(ansible_playbook, inv, sandbox, check=False):
    # 布尔开关以 JSON 形式传入：ansible-core 2.22 要求 when 条件的结果
    # 为布尔类型，key=value 形式传入的字符串 "false" 会被判定为真值字符串。
    extra_vars = json.dumps(
        {
            "baseline_root": str(sandbox),
            "app_root": str(sandbox),
            "env_name": "test",
            "app_manage_accounts": False,
            "app_manage_service": False,
        }
    )
    args = [
        ansible_playbook,
        "-i",
        str(inv),
        "playbooks/deploy.yml",
        "-e",
        extra_vars,
    ]
    if check:
        args += ["--check", "--diff"]
    return run_cmd(args, cwd=ANSIBLE_DIR)


def _changed_count(output: str) -> int:
    match = re.search(r"localhost\s+:.*changed=(\d+)", output)
    assert match, f"输出中找不到 PLAY RECAP：\n{output}"
    return int(match.group(1))


# 结构与接线 ---------------------------------------------------------------

def test_role_structure_is_complete():
    for rel in (
        "defaults/main.yml",
        "vars/main.yml",
        "meta/main.yml",
        "tasks/main.yml",
        "tasks/accounts.yml",
        "tasks/config.yml",
        "tasks/service.yml",
        "handlers/main.yml",
        "templates/app.env.j2",
        "templates/caseapp.service.j2",
    ):
        assert (ROLE_DIR / rel).exists(), f"角色缺少 {rel}"


def test_role_declares_baseline_dependency():
    meta = _load_yaml(ROLE_DIR / "meta" / "main.yml")
    deps = [item.get("role") for item in meta.get("dependencies", [])]
    assert "baseline" in deps


def test_handlers_listen_on_topics_and_tasks_notify():
    handlers = _load_yaml(ROLE_DIR / "handlers" / "main.yml")
    topics = {handler.get("listen") for handler in handlers}
    assert {"restart caseapp", "reload caseapp"} <= topics

    config_tasks = _load_yaml(ROLE_DIR / "tasks" / "config.yml")
    notified = {
        task["notify"] for task in config_tasks if "notify" in task
    }
    assert notified == {"restart caseapp"}, "渲染任务必须且只能通知 restart caseapp 主题"


def test_app_service_tasks_declare_become_explicitly():
    for rel in ("tasks/accounts.yml", "tasks/config.yml", "tasks/service.yml"):
        for task in _load_yaml(ROLE_DIR / rel):
            assert "become" in task, f"{rel} 的任务未显式声明 become：{task.get('name')}"
    for handler in _load_yaml(ROLE_DIR / "handlers" / "main.yml"):
        assert "become" in handler, f"处理器未显式声明 become：{handler.get('name')}"


def test_deploy_playbook_syntax(ansible_playbook):
    result = run_cmd(
        [ansible_playbook, "-i", "inventories/case", "playbooks/deploy.yml", "--syntax-check"],
        cwd=ANSIBLE_DIR,
    )
    assert result.returncode == 0, result.stdout + result.stderr


# 沙箱行为 -----------------------------------------------------------------

def test_deploy_converges_and_handler_fires_on_change(ansible_playbook, tmp_path):
    sandbox = tmp_path / "rootfs"
    inv = _write_local_inventory(tmp_path)
    env_file = sandbox / "etc" / "caseapp" / "app.env"
    unit_file = sandbox / "etc" / "systemd" / "system" / "caseapp.service"
    releases = sandbox / "var" / "lib" / "caseapp" / "releases"

    first = _run_deploy(ansible_playbook, inv, sandbox)
    assert first.returncode == 0, first.stdout + first.stderr
    assert _changed_count(first.stdout) >= 1
    assert releases.is_dir()
    assert stat.S_IMODE(releases.stat().st_mode) == 0o755
    env_text = env_file.read_text(encoding="utf-8")
    assert "APP_PORT=8080" in env_text
    assert "APP_INSTANCE=caseapp-test" in env_text
    assert "ExecStart=/usr/local/bin/caseapp serve --port 8080" in unit_file.read_text(
        encoding="utf-8"
    )
    # 首次渲染产生变更，处理器被通知并进入执行（服务动作关闭时任务跳过）
    assert "RUNNING HANDLER" in first.stdout

    second = _run_deploy(ansible_playbook, inv, sandbox)
    assert second.returncode == 0, second.stdout + second.stderr
    assert _changed_count(second.stdout) == 0, "状态已收敛时复跑必须零变更"
    assert "RUNNING HANDLER" not in second.stdout, "无变更时处理器不得被触发"

    # 漂移：手工改动环境文件后复跑，变更与处理器都应再次出现
    env_file.write_text(env_text + "MANUAL=1\n", encoding="utf-8")
    third = _run_deploy(ansible_playbook, inv, sandbox)
    assert third.returncode == 0, third.stdout + third.stderr
    assert _changed_count(third.stdout) >= 1
    assert "RUNNING HANDLER" in third.stdout
    assert "MANUAL" not in env_file.read_text(encoding="utf-8")


def test_check_mode_reports_drift_without_writing(ansible_playbook, tmp_path):
    """晋级门禁的检查模式环节：漂移后检查模式报告变更，但不落盘修改。"""
    sandbox = tmp_path / "rootfs"
    inv = _write_local_inventory(tmp_path)
    env_file = sandbox / "etc" / "caseapp" / "app.env"

    applied = _run_deploy(ansible_playbook, inv, sandbox)
    assert applied.returncode == 0, applied.stdout + applied.stderr

    drifted = env_file.read_text(encoding="utf-8") + "MANUAL=1\n"
    env_file.write_text(drifted, encoding="utf-8")

    checked = _run_deploy(ansible_playbook, inv, sandbox, check=True)
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert _changed_count(checked.stdout) >= 1, "检查模式必须报告待发生的变更"
    assert env_file.read_text(encoding="utf-8") == drifted, "检查模式不得修改文件"
