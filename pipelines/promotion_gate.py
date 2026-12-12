#!/usr/bin/env python3
"""制品晋级门禁判定（第 14 章 14.4 节）。

部署作业把制品部署到目标环境之前调用本脚本，按晋级策略核对该
制品的证据并给出放行或阻断结论。证据按制品摘要归档在证据目录
下，每类证据一份结构化报告：tests.json（测试结论）、scan.json
（漏洞扫描的严重度计数）、sbom.cdx.json（软件物料清单）、
verify.json（签名与构建证明的验证结论）。策略按目标环境分档
登记在 promotion-policy.json 中：环境越接近生产，要求越严。

本脚本只做门禁判定，不执行部署。判定逐项打印，任一阻断项不
满足即以非零码退出，部署作业在门禁阻断时不得继续。与
check_evidence.py 的分工：check_evidence 核对配置变更的合并门
证据（按提交 SHA 归档），本脚本核对制品证据（按摘要归档）。

用法：
    python3 pipelines/promotion_gate.py --digest <仓库/名称@sha256:摘要> \
        --target-env <dev|staging|prod> \
        [--evidence-dir evidence] [--policy pipelines/promotion-policy.json]

退出码：0 放行；1 阻断（阻断项逐行打印）；2 参数错误。
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

DEFAULT_POLICY = Path(__file__).with_name("promotion-policy.json")


@dataclass
class GateItem:
    """一项门禁判定：名称、是否通过、给执行人看的说明。"""

    name: str
    passed: bool
    detail: str


def parse_digest(reference: str) -> str:
    """从镜像引用中取摘要十六进制串，形态不符时抛 ValueError。"""
    if "@sha256:" not in reference:
        raise ValueError(f"制品必须以摘要引用：{reference}")
    digest = reference.rsplit("@sha256:", 1)[1]
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError(f"摘要形态不符：{reference}")
    return digest


def _load_json(path: Path) -> dict | None:
    """读取一份证据报告；文件缺失、为空或不可解析时返回 None。"""
    if not path.is_file() or path.stat().st_size == 0:
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def evaluate_gate(
    evidence_dir: Path, digest: str, target_env: str, policy: dict
) -> list[GateItem]:
    """按目标环境的策略逐项判定，返回全部判定项（顺序即报告顺序）。"""
    env_policy = policy["environments"][target_env]
    target = evidence_dir / digest
    items: list[GateItem] = []

    if env_policy.get("require_tests", False):
        report = _load_json(target / "tests.json")
        if report is None:
            items.append(GateItem("测试证据", False, "tests.json 缺失或不可解析"))
        elif report.get("conclusion") == "passed":
            items.append(GateItem("测试证据", True, "测试结论为 passed"))
        else:
            items.append(
                GateItem(
                    "测试证据",
                    False,
                    f"测试结论为 {report.get('conclusion')!r}，不是 passed",
                )
            )

    thresholds: dict = env_policy.get("scan") or {}
    if thresholds:
        report = _load_json(target / "scan.json")
        if report is None:
            items.append(GateItem("漏洞扫描", False, "scan.json 缺失或不可解析"))
        else:
            counts = report.get("severity_counts") or {}
            over = [
                f"{level} 实际 {counts.get(level, 0)}，上限 {limit}"
                for level, limit in thresholds.items()
                if counts.get(level, 0) > limit
            ]
            if over:
                items.append(GateItem("漏洞扫描", False, "；".join(over)))
            else:
                summary = "，".join(
                    f"{level} {counts.get(level, 0)}/{limit}"
                    for level, limit in thresholds.items()
                )
                items.append(GateItem("漏洞扫描", True, f"严重度计数在阈值内（{summary}）"))

    if env_policy.get("require_sbom", False):
        sbom = _load_json(target / "sbom.cdx.json")
        if sbom is None:
            items.append(GateItem("物料清单", False, "sbom.cdx.json 缺失或不可解析"))
        elif sbom.get("bomFormat") != "CycloneDX":
            items.append(GateItem("物料清单", False, "sbom.cdx.json 不是 CycloneDX 形态"))
        else:
            items.append(GateItem("物料清单", True, "CycloneDX 物料清单在位"))

    for key, label in (("require_signature", "签名验证"), ("require_attestation", "构建证明")):
        if env_policy.get(key, False):
            field = "signature" if key == "require_signature" else "attestation"
            report = _load_json(target / "verify.json")
            if report is None:
                items.append(GateItem(label, False, "verify.json 缺失或不可解析"))
            elif report.get(field) == "verified":
                items.append(GateItem(label, True, f"{field} 结论为 verified"))
            else:
                items.append(
                    GateItem(label, False, f"{field} 结论为 {report.get(field)!r}，不是 verified")
                )

    return items


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="按晋级策略核对制品证据并判定门禁")
    parser.add_argument("--digest", required=True, help="待晋级的制品引用（名称@sha256:摘要）")
    parser.add_argument("--target-env", required=True, help="目标环境（策略文件中登记的环境名）")
    parser.add_argument(
        "--evidence-dir",
        default="evidence",
        help="证据归档根目录（默认 evidence）",
    )
    parser.add_argument(
        "--policy",
        default=str(DEFAULT_POLICY),
        help="晋级策略文件（默认 pipelines/promotion-policy.json）",
    )
    args = parser.parse_args(argv)

    try:
        digest = parse_digest(args.digest)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    policy_path = Path(args.policy)
    if not policy_path.is_file():
        print(f"策略文件不存在：{policy_path}", file=sys.stderr)
        return 2
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    if args.target_env not in policy.get("environments", {}):
        print(f"策略未登记目标环境：{args.target_env}", file=sys.stderr)
        return 2

    items = evaluate_gate(Path(args.evidence_dir), digest, args.target_env, policy)
    blocked = False
    for item in items:
        mark = "通过" if item.passed else "阻断"
        print(f"[{mark}] {item.name}：{item.detail}")
        blocked = blocked or not item.passed
    if blocked:
        print(f"门禁阻断：{args.digest} 不得晋级到 {args.target_env}")
        return 1
    print(f"门禁放行：{args.digest} 可晋级到 {args.target_env}（{len(items)} 项全过）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
