"""Vault 多口令分级检查：标签的真实语义与口令的隔离作用分别断言。

演示件 secrets/dev_vault.yml 以标签 dev 加密，与无标签的
secrets/case_vault.yml 并存，演示按环境分口令的形态。实测口径：
标签是选择与归属机制，不是隔离边界——解密时提供的口令都会被
尝试，单个口令文件（无论带不带标签）口令正确即可打开；隔离靠
的是不同环境使用不同口令、且口令只发放给对应环境。断言：文件头
带 dev 标签；以 --vault-id dev@口令文件 可以解密且内容符合预期；
无标签口令文件在口令正确时同样打开；口令错误时一律被拒。
演示口令随书公开，文件内容全部为虚构值。
"""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from conftest import ANSIBLE_DIR, REPO_ROOT, run_cmd

DEV_VAULT_FILE = ANSIBLE_DIR / "secrets" / "dev_vault.yml"
DEV_PASSWORD = "-".join(["caseops", "dev", "demo"])


def _vault_binary() -> str:
    candidate = Path(sys.executable).parent / "ansible-vault"
    if candidate.exists():
        return str(candidate)
    found = shutil.which("ansible-vault")
    assert found, "找不到 ansible-vault"
    return found


@pytest.fixture(scope="module")
def dev_password_file(tmp_path_factory):
    path = tmp_path_factory.mktemp("vaultid") / "dev-pass.txt"
    path.write_text(DEV_PASSWORD, encoding="utf-8")
    return path


def test_dev_vault_carries_label():
    first_line = DEV_VAULT_FILE.read_text(encoding="utf-8").splitlines()[0]
    assert first_line == "$ANSIBLE_VAULT;1.2;AES256;dev"
    raw = DEV_VAULT_FILE.read_bytes()
    assert b"demo-only-dev-token" not in raw


def test_dev_vault_opens_with_matching_vault_id(dev_password_file):
    result = run_cmd(
        [
            _vault_binary(),
            "view",
            str(DEV_VAULT_FILE),
            "--vault-id",
            f"dev@{dev_password_file}",
        ],
        cwd=REPO_ROOT,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    data = yaml.safe_load(result.stdout)
    assert data["case_dev_token"] == "demo-only-dev-token"


def test_single_secret_is_tried_regardless_of_label(dev_password_file):
    """只提供一个口令时，标签不参与筛选：口令正确即可打开。

    这条断言固定标签的语义边界：标签负责多口令场景下的选择与
    加密归属，隔离作用来自分口令本身，不来自标签。
    """
    result = run_cmd(
        [
            _vault_binary(),
            "view",
            str(DEV_VAULT_FILE),
            "--vault-password-file",
            str(dev_password_file),
        ],
        cwd=REPO_ROOT,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_dev_vault_rejects_wrong_password_for_label(tmp_path):
    wrong = tmp_path / "wrong.txt"
    wrong.write_text("not-the-dev-password", encoding="utf-8")
    result = run_cmd(
        [
            _vault_binary(),
            "view",
            str(DEV_VAULT_FILE),
            "--vault-id",
            f"dev@{wrong}",
        ],
        cwd=REPO_ROOT,
    )
    assert result.returncode != 0
