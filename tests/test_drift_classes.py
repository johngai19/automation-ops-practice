"""漂移四类检查：核查通道的检出范围与收敛通道的处置范围逐项对齐。

四类漂移分别注入沙箱，逐项断言检出与处置的实际结果：
权限漂移、内容漂移、对象缺失三类被核查通道检出、被变更通道收敛；
冗余对象（期望定义之外的文件）两条通道都不处理——收敛只管理已
声明的对象，冗余的处置靠显式 absent 声明，不在通用通道职责内。
本文件把这一边界固定成可执行断言，防止通道职责被含糊扩大。
"""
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


def _run(ansible_playbook, inv, playbook, sandbox):
    return run_cmd(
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


def _applied_sandbox(ansible_playbook, tmp_path):
    sandbox = tmp_path / "rootfs"
    inv = _write_local_inventory(tmp_path)
    applied = _run(ansible_playbook, inv, "playbooks/site.yml", sandbox)
    assert applied.returncode == 0, applied.stdout + applied.stderr
    return inv, sandbox


def test_permission_drift_detected_and_converged(ansible_playbook, tmp_path):
    inv, sandbox = _applied_sandbox(ansible_playbook, tmp_path)
    lib_dir = sandbox / "var" / "lib" / "caseapp"
    lib_dir.chmod(0o777)
    bad = _run(ansible_playbook, inv, "playbooks/check.yml", sandbox)
    assert bad.returncode != 0, "权限漂移必须被核查通道检出"
    fixed = _run(ansible_playbook, inv, "playbooks/site.yml", sandbox)
    assert fixed.returncode == 0
    ok = _run(ansible_playbook, inv, "playbooks/check.yml", sandbox)
    assert ok.returncode == 0, ok.stdout + ok.stderr


def test_content_drift_detected_and_converged(ansible_playbook, tmp_path):
    inv, sandbox = _applied_sandbox(ansible_playbook, tmp_path)
    app_conf = sandbox / "etc" / "caseapp" / "app.conf"
    original = app_conf.read_text(encoding="utf-8")
    app_conf.write_text(original + "manual.edit=1\n", encoding="utf-8")
    bad = _run(ansible_playbook, inv, "playbooks/check.yml", sandbox)
    assert bad.returncode != 0, "内容漂移必须被核查通道检出"
    fixed = _run(ansible_playbook, inv, "playbooks/site.yml", sandbox)
    assert fixed.returncode == 0
    assert app_conf.read_text(encoding="utf-8") == original
    ok = _run(ansible_playbook, inv, "playbooks/check.yml", sandbox)
    assert ok.returncode == 0, ok.stdout + ok.stderr


def test_missing_object_detected_and_restored(ansible_playbook, tmp_path):
    inv, sandbox = _applied_sandbox(ansible_playbook, tmp_path)
    managed = sandbox / "etc" / "caseapp" / "managed-files.txt"
    managed.unlink()
    bad = _run(ansible_playbook, inv, "playbooks/check.yml", sandbox)
    assert bad.returncode != 0, "对象缺失必须被核查通道检出"
    assert not managed.exists(), "核查通道不得顺手修复"
    fixed = _run(ansible_playbook, inv, "playbooks/site.yml", sandbox)
    assert fixed.returncode == 0
    assert managed.exists()


def test_unmanaged_object_is_out_of_scope(ansible_playbook, tmp_path):
    inv, sandbox = _applied_sandbox(ansible_playbook, tmp_path)
    stray = sandbox / "etc" / "caseapp" / "handmade.conf"
    stray.write_text("local.only=1\n", encoding="utf-8")
    ok = _run(ansible_playbook, inv, "playbooks/check.yml", sandbox)
    assert ok.returncode == 0, "期望定义之外的对象不属于核查范围"
    applied = _run(ansible_playbook, inv, "playbooks/site.yml", sandbox)
    assert applied.returncode == 0
    assert stray.exists(), "收敛不删除未声明对象，冗余处置靠显式 absent 声明"
