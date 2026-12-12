#!/usr/bin/env python3
"""Semaphore 声明式导入入口。

用法：
    SEMAPHORE_API_TOKEN=<令牌> python3 import_semaphore.py \
        --base-url http://localhost:3000 --definitions definitions/case.yml

令牌只经环境变量注入。重复执行收敛到定义描述的状态，第二次起
不产生创建与更新动作；退出码在发生变更时为 0，有错误时非 0。
"""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from semaphore_import.client import SemaphoreClient, SemaphoreError
from semaphore_import.importer import Importer, load_definitions


def main() -> int:
    parser = argparse.ArgumentParser(description="把声明式定义导入 Semaphore")
    parser.add_argument("--base-url", required=True, help="Semaphore 实例地址")
    parser.add_argument(
        "--definitions",
        default=str(Path(__file__).resolve().parent / "definitions" / "case.yml"),
        help="定义文件路径",
    )
    args = parser.parse_args()

    token = os.environ.get("SEMAPHORE_API_TOKEN")
    if not token:
        print("缺少环境变量 SEMAPHORE_API_TOKEN", file=sys.stderr)
        return 2
    client = SemaphoreClient(args.base_url, token)
    try:
        report = Importer(client).apply(load_definitions(args.definitions))
    except SemaphoreError as exc:
        print(f"导入失败：{exc}", file=sys.stderr)
        return 1
    for label in report.created:
        print(f"created   {label}")
    for label in report.updated:
        print(f"updated   {label}")
    for label in report.unchanged:
        print(f"unchanged {label}")
    print(
        f"合计：创建 {len(report.created)}，更新 {len(report.updated)}，"
        f"未变更 {len(report.unchanged)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
