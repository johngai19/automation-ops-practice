"""Vault 演示文件检查：仓库中只存密文，正确口令可解，错误口令被拒。

演示口令随书公开，文件内容全部为虚构值；本测试验证的是机制，
不是任何真实凭据。
"""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from conftest import ANSIBLE_DIR, REPO_ROOT, run_cmd

VAULT_FILE = ANSIBLE_DIR / "secrets" / "case_vault.yml"
DEMO_PASSWORD = "case-vault-demo-password"


def _vault_binary() -> str:
    candidate = Path(sys.executable).parent / "ansible-vault"
    if candidate.exists():
        return str(candidate)
    found = shutil.which("ansible-vault")
    assert found, "找不到 ansible-vault"
    return found


@pytest.fixture(scope="module")
def password_file(tmp_path_factory):
    path = tmp_path_factory.mktemp("vault") / "pass.txt"
    path.write_text(DEMO_PASSWORD, encoding="utf-8")
    return path


def test_vault_file_is_ciphertext_only():
    raw = VAULT_FILE.read_bytes()
    assert raw.startswith(b"$ANSIBLE_VAULT;")
    assert b"demo-only-db-password" not in raw
    assert b"demo-only-api-token" not in raw


def test_vault_decrypts_with_demo_password(password_file):
    result = run_cmd(
        [_vault_binary(), "view", str(VAULT_FILE), "--vault-password-file", str(password_file)],
        cwd=REPO_ROOT,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    data = yaml.safe_load(result.stdout)
    assert data["case_db_password"] == "demo-only-db-password"
    assert data["case_api_token"] == "demo-only-api-token"


def test_vault_rejects_wrong_password(tmp_path):
    wrong = tmp_path / "wrong.txt"
    wrong.write_text("not-the-password", encoding="utf-8")
    result = run_cmd(
        [_vault_binary(), "view", str(VAULT_FILE), "--vault-password-file", str(wrong)],
        cwd=REPO_ROOT,
    )
    assert result.returncode != 0
