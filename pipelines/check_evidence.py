#!/usr/bin/env python3
"""晋级证据核对（第 11 章 11.7 节）。

晋级流水线在执行任何变更前调用本脚本，核对目标提交的合并门证据是否齐备。
证据按提交 SHA 归档在证据目录下，每类证据一个文件，文件内容至少包含
与该 SHA 对应的结构化报告。本脚本只核对存在性与 SHA 绑定关系，
不判断报告内容是否通过——内容判定由各检查层自己的门禁负责，
晋级通道只确认「证据在、且属于这一提交」。

用法：
    python3 pipelines/check_evidence.py --sha <提交SHA> [--evidence-dir evidence]

退出码：0 证据齐备；1 有缺项（缺项逐行打印）；2 参数错误。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# 合并门四层证据的文件名约定，与第 9 章五层测试中的自动层对应：
# 语法检查、规范检查、结构断言与单元测试、Molecule 场景。
REQUIRED_EVIDENCE = (
    "syntax.json",
    "lint.json",
    "tests.json",
    "molecule.json",
)


def missing_evidence(evidence_dir: Path, sha: str) -> list[str]:
    """返回缺失的证据文件名列表。证据按 <evidence_dir>/<sha>/ 归档。"""
    target = evidence_dir / sha
    missing = []
    for name in REQUIRED_EVIDENCE:
        item = target / name
        if not item.is_file() or item.stat().st_size == 0:
            missing.append(name)
    return missing


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="核对晋级证据是否齐备")
    parser.add_argument("--sha", required=True, help="待晋级的提交 SHA")
    parser.add_argument(
        "--evidence-dir",
        default="evidence",
        help="证据归档根目录（默认 evidence）",
    )
    args = parser.parse_args(argv)

    if len(args.sha) < 7:
        print(f"提交 SHA 长度不足：{args.sha}", file=sys.stderr)
        return 2

    missing = missing_evidence(Path(args.evidence_dir), args.sha)
    if missing:
        for name in missing:
            print(f"缺失证据：{args.sha}/{name}")
        return 1
    print(f"证据齐备：{args.sha}（{len(REQUIRED_EVIDENCE)} 类）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
