#!/usr/bin/env python3
"""Semaphore 审计导出入口。

用法：
    SEMAPHORE_API_TOKEN=<令牌> python3 export_audit.py \
        --base-url http://localhost:3000 --project caseops --output audit.jsonl

按项目名定位项目，导出其全部任务历史并做完整性对账；
有记录缺必填字段时退出码为 1，对账结论同时打印到标准输出。
"""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from semaphore_import.audit import export_tasks, write_jsonl
from semaphore_import.client import SemaphoreClient, SemaphoreError


def main() -> int:
    parser = argparse.ArgumentParser(description="导出 Semaphore 任务审计记录")
    parser.add_argument("--base-url", required=True, help="Semaphore 实例地址")
    parser.add_argument("--project", required=True, help="项目名")
    parser.add_argument("--output", required=True, help="JSONL 输出路径")
    args = parser.parse_args()

    token = os.environ.get("SEMAPHORE_API_TOKEN")
    if not token:
        print("缺少环境变量 SEMAPHORE_API_TOKEN", file=sys.stderr)
        return 2
    client = SemaphoreClient(args.base_url, token)
    try:
        projects = client.list_projects()
        project = next((p for p in projects if p.get("name") == args.project), None)
        if project is None:
            print(f"项目不存在：{args.project}", file=sys.stderr)
            return 1
        result = export_tasks(client, project["id"])
    except SemaphoreError as exc:
        print(f"导出失败：{exc}", file=sys.stderr)
        return 1
    write_jsonl(result, args.output)
    print(f"导出 {len(result.records)} 条，状态分布：{result.status_counts}")
    if not result.ok:
        for item in result.missing_fields:
            print(f"对账异常：{item}", file=sys.stderr)
        return 1
    print("对账通过：必填字段齐全")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
