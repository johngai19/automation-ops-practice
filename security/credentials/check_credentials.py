#!/usr/bin/env python3
"""凭据登记表核查（第 24 章 24.10 节）。

按 credential-registry.yaml 的登记逐项核查凭据的时效与登记
完整性。阻断项四类：已过期仍登记为在用；轮换逾期（签发日期
加轮换周期早于核查日）；长期形态既无到期日也无轮换周期，时
效不受任何机制约束；登记不完整（缺负责人或作用域）。提醒项
一类：三十天内到期。已停用条目只核对登记完整性，不核对时效。

核查日以 --today 显式给出而不是读系统时钟：核查结论要能随
登记表一起归档复算，同一登记表在任何时间复跑得到同一结论。

用法：
    python3 security/credentials/check_credentials.py \
        [--registry security/credentials/credential-registry.yaml] \
        --today 2026-12-13

退出码：0 无阻断项；1 有阻断项（逐行打印）；2 参数或文件错误。
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import yaml

DEFAULT_REGISTRY = Path(__file__).with_name("credential-registry.yaml")
LONG_LIVED_FORMS = {"长期静态密钥", "平台令牌", "证书", "签名密钥"}
EXPIRY_WARNING_DAYS = 30


@dataclass
class Finding:
    """一条核查发现：条目名、级别（阻断或提醒）、说明。"""

    name: str
    blocking: bool
    message: str


def parse_date(value: object) -> date | None:
    if value is None:
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def check_entry(entry: dict, today: date) -> list[Finding]:
    name = entry.get("name", "<未命名>")
    findings: list[Finding] = []

    if not entry.get("owner") or not entry.get("scope"):
        findings.append(Finding(name, True, "登记不完整：缺负责人或作用域"))
    if entry.get("status") == "已停用":
        return findings

    expires_on = parse_date(entry.get("expires_on"))
    issued_on = parse_date(entry.get("issued_on"))
    rotation_days = entry.get("rotation_days")

    if expires_on is not None:
        if expires_on < today:
            findings.append(
                Finding(name, True, f"已于 {expires_on.isoformat()} 到期，仍登记为在用")
            )
        elif expires_on <= today + timedelta(days=EXPIRY_WARNING_DAYS):
            findings.append(
                Finding(name, False, f"将于 {expires_on.isoformat()} 到期，距核查日三十天内")
            )

    if rotation_days:
        if issued_on is None:
            findings.append(
                Finding(name, True, "登记了轮换周期但缺签发日期，轮换时点无法计算")
            )
        else:
            next_rotation = issued_on + timedelta(days=int(rotation_days))
            if next_rotation < today:
                findings.append(
                    Finding(
                        name,
                        True,
                        f"轮换逾期：周期 {rotation_days} 天，下一次轮换应为 "
                        f"{next_rotation.isoformat()}",
                    )
                )
    elif entry.get("form") in LONG_LIVED_FORMS and expires_on is None:
        findings.append(
            Finding(name, True, "长期形态既无到期日也无轮换周期，时效不受约束")
        )

    return findings


def check_registry(doc: dict, today: date) -> list[Finding]:
    findings: list[Finding] = []
    for entry in doc.get("credentials", []):
        findings.extend(check_entry(entry, today))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="凭据登记表核查")
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    parser.add_argument("--today", required=True, help="核查日，格式 YYYY-MM-DD")
    args = parser.parse_args(argv)

    try:
        today = date.fromisoformat(args.today)
    except ValueError:
        print(f"核查日格式错误：{args.today}", file=sys.stderr)
        return 2
    try:
        doc = yaml.safe_load(args.registry.read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"登记表不存在：{args.registry}", file=sys.stderr)
        return 2

    findings = check_registry(doc, today)
    blocking = [f for f in findings if f.blocking]
    for finding in findings:
        level = "阻断" if finding.blocking else "提醒"
        print(f"[{level}] {finding.name}：{finding.message}")
    total = len(doc.get("credentials", []))
    print(f"核查完成：{total} 条登记，阻断 {len(blocking)} 项，提醒 {len(findings) - len(blocking)} 项")
    return 1 if blocking else 0


if __name__ == "__main__":
    raise SystemExit(main())
