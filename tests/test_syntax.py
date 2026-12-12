"""语法检查：两个通道的 playbook 必须通过 ansible-playbook --syntax-check。"""
import pytest

from conftest import ANSIBLE_DIR, run_cmd

PLAYBOOKS = ["playbooks/site.yml", "playbooks/check.yml"]


@pytest.mark.parametrize("playbook", PLAYBOOKS)
def test_playbook_syntax(ansible_playbook, playbook):
    result = run_cmd(
        [ansible_playbook, "-i", "inventories/case", playbook, "--syntax-check"],
        cwd=ANSIBLE_DIR,
    )
    assert result.returncode == 0, result.stdout + result.stderr
