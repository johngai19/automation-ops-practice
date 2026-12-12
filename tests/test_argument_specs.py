"""角色参数规格检查：argument_specs 在任务执行前校验输入契约。

合法输入时角色照常在沙箱内收敛；把开关参数传成非布尔字符串时，
校验在任何任务执行之前失败，错误信息指明参数名——契约错误与
执行错误由此分开，调用方不必从任务输出里反推参数问题。
"""
import json
import sys
from pathlib import Path

import yaml

from conftest import ANSIBLE_DIR, run_cmd

ROLE_DIR = ANSIBLE_DIR / "roles" / "app_service"
SPECS = ROLE_DIR / "meta" / "argument_specs.yml"


def _write_local_inventory(tmp_path: Path) -> Path:
    inv = tmp_path / "inventory.ini"
    inv.write_text(
        "[app]\n"
        "localhost ansible_connection=local "
        f"ansible_python_interpreter={sys.executable}\n",
        encoding="utf-8",
    )
    return inv


def _run_deploy_with(ansible_playbook, inv, sandbox, overrides):
    extra_vars = {
        "baseline_root": str(sandbox),
        "app_root": str(sandbox),
        "env_name": "test",
        "app_manage_accounts": False,
        "app_manage_service": False,
    }
    extra_vars.update(overrides)
    return run_cmd(
        [
            ansible_playbook,
            "-i",
            str(inv),
            "playbooks/deploy.yml",
            "-e",
            json.dumps(extra_vars),
        ],
        cwd=ANSIBLE_DIR,
    )


def test_argument_specs_cover_public_knobs():
    with SPECS.open(encoding="utf-8") as fh:
        specs = yaml.safe_load(fh)
    options = specs["argument_specs"]["main"]["options"]
    for knob in (
        "app_root",
        "app_become",
        "app_manage_accounts",
        "app_manage_service",
        "app_dirs",
        "app_env",
    ):
        assert knob in options, f"公开旋钮 {knob} 未进参数规格"
    assert options["app_manage_service"]["type"] == "bool"
    assert options["app_dirs"]["elements"] == "dict"


def test_valid_input_still_converges(ansible_playbook, tmp_path):
    sandbox = tmp_path / "rootfs"
    inv = _write_local_inventory(tmp_path)
    result = _run_deploy_with(ansible_playbook, inv, sandbox, {})
    assert result.returncode == 0, result.stdout + result.stderr


def test_wrong_type_fails_before_any_task(ansible_playbook, tmp_path):
    sandbox = tmp_path / "rootfs"
    inv = _write_local_inventory(tmp_path)
    result = _run_deploy_with(
        ansible_playbook, inv, sandbox, {"app_manage_service": "not-a-bool"}
    )
    assert result.returncode != 0, "类型不符必须被参数规格拦下"
    combined = result.stdout + result.stderr
    assert "app_manage_service" in combined
    # 校验失败发生在任务执行之前：沙箱里不应出现角色建立的目录
    assert not (sandbox / "etc" / "systemd" / "system").exists()
