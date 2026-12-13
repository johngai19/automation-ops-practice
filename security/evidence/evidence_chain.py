#!/usr/bin/env python3
"""变更证据链的组装与校验（第 23 章 23.3 至 23.6 节）。

一次变更从提交到上线的每个阶段都留下一份记录，分散在各系统
的审计日志里。本工具把一次发布的各阶段事件按时间顺序组装成
一条证据链：每条记录登记阶段、执行者、时间与该阶段的连接键
（提交 SHA、制品摘要、运行编号等），并带上前一条记录的哈希，
本条记录的哈希由规范化 JSON 计算。任一环节的事后改动都会让
它自己与它之后所有记录的哈希对不上，校验模式逐项复算并在第
一处不一致处停下报告。

链的起点哈希由被发布对象（subject）的规范化 JSON 计算，使
证据链与具体的制品摘要绑定：同一条链换一个摘要即整体失效。

用法：
    python3 security/evidence/evidence_chain.py build \
        --events example-events.json --out example-chain.json
    python3 security/evidence/evidence_chain.py verify \
        --chain example-chain.json

退出码：0 组装或校验通过；1 校验不一致（逐行打印）；2 参数或
文件错误。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path


def canonical(obj: object) -> bytes:
    """把对象序列化为规范化 JSON 字节串，作为哈希输入。

    键排序、分隔符固定、非 ASCII 字符不转义，保证同一对象在
    任何机器上算出同一哈希。
    """
    return json.dumps(
        obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")


def digest_of(obj: object) -> str:
    return hashlib.sha256(canonical(obj)).hexdigest()


def record_hash(record: dict) -> str:
    """按记录的固定字段集计算哈希，字段集之外的键不参与。"""
    payload = {
        "seq": record["seq"],
        "stage": record["stage"],
        "actor": record["actor"],
        "timestamp": record["timestamp"],
        "refs": record["refs"],
        "prev_hash": record["prev_hash"],
    }
    return digest_of(payload)


def build_chain(events_doc: dict) -> dict:
    """把事件文档组装成证据链。

    事件按给定的顺序入链，顺序即阶段发生的顺序；组装时不重排，
    顺序错误属于上游采集问题，应在事件文档处修正而不是在链里
    掩盖。每条记录的 prev_hash 指向前一条记录的哈希，首条指向
    subject 的哈希。
    """
    subject = events_doc["subject"]
    records: list[dict] = []
    prev_hash = digest_of(subject)
    for seq, event in enumerate(events_doc["events"], start=1):
        record = {
            "seq": seq,
            "stage": event["stage"],
            "actor": event["actor"],
            "timestamp": event["timestamp"],
            "refs": event["refs"],
            "prev_hash": prev_hash,
        }
        record["hash"] = record_hash(record)
        prev_hash = record["hash"]
        records.append(record)
    return {"subject": subject, "records": records, "head": prev_hash}


def verify_chain(chain: dict) -> list[str]:
    """逐项复验证据链，返回问题清单；清单为空表示校验通过。"""
    problems: list[str] = []
    records = chain.get("records")
    if not records:
        return ["证据链没有记录"]
    prev_hash = digest_of(chain["subject"])
    for expect_seq, record in enumerate(records, start=1):
        label = f"第 {expect_seq} 条（{record.get('stage', '?')}）"
        if record.get("seq") != expect_seq:
            problems.append(f"{label}：序号不连续，登记为 {record.get('seq')}")
            break
        if record.get("prev_hash") != prev_hash:
            problems.append(f"{label}：prev_hash 与前一条记录的哈希不一致")
            break
        if record.get("hash") != record_hash(record):
            problems.append(f"{label}：记录哈希复算不一致，内容已被改动")
            break
        prev_hash = record["hash"]
    if not problems and chain.get("head") != prev_hash:
        problems.append("链头哈希与末条记录不一致")
    return problems


def load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"文件不存在：{path}", file=sys.stderr)
        raise SystemExit(2)
    except json.JSONDecodeError as exc:
        print(f"JSON 解析失败：{path}：{exc}", file=sys.stderr)
        raise SystemExit(2)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="变更证据链组装与校验")
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build", help="把事件文档组装成证据链")
    p_build.add_argument("--events", type=Path, required=True)
    p_build.add_argument("--out", type=Path, required=True)

    p_verify = sub.add_parser("verify", help="复验证据链完整性")
    p_verify.add_argument("--chain", type=Path, required=True)

    args = parser.parse_args(argv)

    if args.command == "build":
        chain = build_chain(load_json(args.events))
        args.out.write_text(
            json.dumps(chain, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"证据链已组装：{len(chain['records'])} 条记录，链头 {chain['head']}")
        return 0

    chain = load_json(args.chain)
    problems = verify_chain(chain)
    if problems:
        for problem in problems:
            print(f"[不一致] {problem}")
        return 1
    for record in chain["records"]:
        print(f"[通过] 第 {record['seq']} 条 {record['stage']}：哈希与链接复算一致")
    print(f"证据链校验通过：{len(chain['records'])} 条记录，链头 {chain['head']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
