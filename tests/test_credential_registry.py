"""凭据登记核查的结构与行为断言（第 24 章）。

仓内登记表在核查日 2026-12-13 下恰有一条阻断项（旧式独立
运行器注册令牌轮换逾期），其余条目无发现；合成登记逐项覆盖
四类阻断与一类提醒的判定分支。核查日显式传入，结论可复算。
"""

from __future__ import annotations

import subprocess
import sys
from datetime import date
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
CHECKER = REPO / "security" / "credentials" / "check_credentials.py"
REGISTRY = REPO / "security" / "credentials" / "credential-registry.yaml"

sys.path.insert(0, str(CHECKER.parent))
from check_credentials import check_registry  # noqa: E402

TODAY = date(2026, 12, 13)


def load_registry() -> dict:
    return yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))


def entry(**overrides) -> dict:
    base = {
        "name": "合成条目",
        "form": "平台令牌",
        "issuer": "example",
        "holder": "example",
        "scope": "限定范围",
        "owner": "平台组",
        "issued_on": date(2026, 1, 1),
        "expires_on": None,
        "rotation_days": 365,
        "status": "在用",
    }
    base.update(overrides)
    return base


def findings_for(*entries: dict) -> list:
    return check_registry({"credentials": list(entries)}, TODAY)


def test_case_registry_has_single_known_blocking():
    findings = check_registry(load_registry(), TODAY)
    blocking = [f for f in findings if f.blocking]
    assert len(blocking) == 1
    assert blocking[0].name == "旧式独立运行器注册令牌"
    assert "轮换逾期" in blocking[0].message
    assert [f for f in findings if not f.blocking] == []


def test_case_registry_cli_exit_code():
    result = subprocess.run(
        [
            sys.executable,
            str(CHECKER),
            "--registry",
            str(REGISTRY),
            "--today",
            "2026-12-13",
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1
    assert "阻断 1 项" in result.stdout


def test_expired_but_active_is_blocking():
    findings = findings_for(entry(expires_on=date(2026, 6, 1)))
    assert any(f.blocking and "到期" in f.message for f in findings)


def test_long_lived_without_expiry_or_rotation_is_blocking():
    findings = findings_for(entry(expires_on=None, rotation_days=None))
    assert any(f.blocking and "不受约束" in f.message for f in findings)


def test_missing_owner_or_scope_is_blocking():
    findings = findings_for(entry(owner=None))
    assert any(f.blocking and "登记不完整" in f.message for f in findings)


def test_short_lived_forms_need_no_rotation():
    findings = findings_for(
        entry(form="OIDC 联邦", expires_on=None, rotation_days=None)
    )
    assert findings == []


def test_expiry_within_thirty_days_warns():
    findings = findings_for(entry(expires_on=date(2027, 1, 5)))
    assert findings and all(not f.blocking for f in findings)


def test_retired_entry_skips_freshness_checks():
    findings = findings_for(
        entry(status="已停用", expires_on=date(2025, 1, 1), rotation_days=None)
    )
    assert findings == []
