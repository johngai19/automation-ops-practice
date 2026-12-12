"""错误处理演示检查：block/rescue/always 任务组的两条路径都按定义执行。

成功路径：发布状态落盘 released，always 的执行标记照常写入。
失败路径：注入失败后 rescue 接管，状态置为 held，主任务组的落盘动作
不发生；always 仍然执行，证明收尾动作不依赖主组结果。
"""
import json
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


def _run_demo(ansible_playbook, inv, sandbox, fail: bool):
    extra_vars = json.dumps(
        {"rescue_demo_root": str(sandbox), "rescue_demo_fail": fail}
    )
    return run_cmd(
        [
            ansible_playbook,
            "-i",
            str(inv),
            "playbooks/rescue_demo.yml",
            "-e",
            extra_vars,
        ],
        cwd=ANSIBLE_DIR,
    )


def test_block_success_path(ansible_playbook, tmp_path):
    sandbox = tmp_path / "rootfs"
    inv = _write_local_inventory(tmp_path)
    result = _run_demo(ansible_playbook, inv, sandbox, fail=False)
    assert result.returncode == 0, result.stdout + result.stderr
    state = sandbox / "var" / "lib" / "caseapp" / "release.state"
    marker = sandbox / "var" / "lib" / "caseapp" / "last-run.marker"
    assert state.read_text(encoding="utf-8") == "state=released\n"
    assert marker.exists(), "成功路径下 always 必须执行"


def test_block_failure_path_enters_rescue(ansible_playbook, tmp_path):
    sandbox = tmp_path / "rootfs"
    inv = _write_local_inventory(tmp_path)
    result = _run_demo(ansible_playbook, inv, sandbox, fail=True)
    # rescue 接管后 playbook 整体仍以成功结束，失败被处置而不是向上抛
    assert result.returncode == 0, result.stdout + result.stderr
    state = sandbox / "var" / "lib" / "caseapp" / "release.state"
    marker = sandbox / "var" / "lib" / "caseapp" / "last-run.marker"
    assert state.read_text(encoding="utf-8") == "state=held\n"
    assert marker.exists(), "失败路径下 always 必须执行"
    assert "rescue" in result.stdout.lower() or "held" in result.stdout
