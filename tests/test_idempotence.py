"""幂等与收敛检查：在沙箱根目录中真实执行基线 playbook。

顺序即断言：首跑建立期望状态；人为制造漂移（改文件内容、改目录权限位）
后复跑必须把状态收敛回来；三跑必须零变更。只读核查通道在状态完好时
通过，文件被删后必须报错，且报错后不做任何修复。
"""
import re
import stat
import sys
from pathlib import Path

from conftest import ANSIBLE_DIR, run_cmd


def _write_local_inventory(tmp_path: Path) -> Path:
    inv = tmp_path / "inventory.ini"
    inv.write_text(
        "localhost ansible_connection=local "
        f"ansible_python_interpreter={sys.executable}\n",
        encoding="utf-8",
    )
    return inv


def _run_playbook(ansible_playbook, inv, playbook, sandbox):
    result = run_cmd(
        [
            ansible_playbook,
            "-i",
            str(inv),
            playbook,
            "-e",
            f"baseline_root={sandbox}",
            "-e",
            "env_name=test",
        ],
        cwd=ANSIBLE_DIR,
    )
    return result


def _changed_count(output: str) -> int:
    match = re.search(r"localhost\s+:.*changed=(\d+)", output)
    assert match, f"输出中找不到 PLAY RECAP：\n{output}"
    return int(match.group(1))


def test_convergence_and_idempotence(ansible_playbook, tmp_path):
    sandbox = tmp_path / "rootfs"
    inv = _write_local_inventory(tmp_path)
    app_conf = sandbox / "etc" / "caseapp" / "app.conf"
    lib_dir = sandbox / "var" / "lib" / "caseapp"

    first = _run_playbook(ansible_playbook, inv, "playbooks/site.yml", sandbox)
    assert first.returncode == 0, first.stdout + first.stderr
    assert _changed_count(first.stdout) >= 1
    assert app_conf.exists()
    content = app_conf.read_text(encoding="utf-8")
    assert "environment=test" in content
    assert "log.level=INFO" in content
    assert stat.S_IMODE(lib_dir.stat().st_mode) == 0o750

    # 人为漂移：改文件内容、放宽目录权限位
    app_conf.write_text(content + "manual.edit=1\n", encoding="utf-8")
    lib_dir.chmod(0o777)

    second = _run_playbook(ansible_playbook, inv, "playbooks/site.yml", sandbox)
    assert second.returncode == 0, second.stdout + second.stderr
    assert _changed_count(second.stdout) >= 1, "漂移后复跑必须产生收敛变更"
    assert "manual.edit" not in app_conf.read_text(encoding="utf-8")
    assert stat.S_IMODE(lib_dir.stat().st_mode) == 0o750

    third = _run_playbook(ansible_playbook, inv, "playbooks/site.yml", sandbox)
    assert third.returncode == 0, third.stdout + third.stderr
    assert _changed_count(third.stdout) == 0, "状态已收敛时复跑必须零变更"


def test_check_channel_detects_without_repairing(ansible_playbook, tmp_path):
    sandbox = tmp_path / "rootfs"
    inv = _write_local_inventory(tmp_path)
    app_conf = sandbox / "etc" / "caseapp" / "app.conf"

    applied = _run_playbook(ansible_playbook, inv, "playbooks/site.yml", sandbox)
    assert applied.returncode == 0, applied.stdout + applied.stderr

    ok = _run_playbook(ansible_playbook, inv, "playbooks/check.yml", sandbox)
    assert ok.returncode == 0, ok.stdout + ok.stderr

    app_conf.unlink()
    bad = _run_playbook(ansible_playbook, inv, "playbooks/check.yml", sandbox)
    assert bad.returncode != 0, "文件缺失时核查通道必须报错"
    assert not app_conf.exists(), "核查通道不得修复状态"
