"""证据链组装与校验的黑盒测试（第 23 章）。

以子进程调用 evidence_chain.py：仓内示例事件组装后校验通过；
改动任一记录的字段、交换两条记录顺序、改动 subject 摘要三
种篡改都被校验检出并以退出码 1 报告；文件缺失以退出码 2
报告。
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TOOL = REPO / "security" / "evidence" / "evidence_chain.py"
EVENTS = REPO / "security" / "evidence" / "example-events.json"
EXAMPLE_CHAIN = REPO / "security" / "evidence" / "example-chain.json"


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(TOOL), *args],
        capture_output=True,
        text=True,
    )


def build(tmp_path: Path) -> Path:
    out = tmp_path / "chain.json"
    result = run("build", "--events", str(EVENTS), "--out", str(out))
    assert result.returncode == 0, result.stdout + result.stderr
    return out


def verify(chain: Path) -> subprocess.CompletedProcess:
    return run("verify", "--chain", str(chain))


def test_example_chain_file_matches_events():
    # 仓内归档的示例链必须与示例事件逐字可复算：归档后被改动
    # 的链文件在测试里现形。
    doc = json.loads(EXAMPLE_CHAIN.read_text(encoding="utf-8"))
    events = json.loads(EVENTS.read_text(encoding="utf-8"))
    assert doc["subject"] == events["subject"]
    assert [r["stage"] for r in doc["records"]] == [
        e["stage"] for e in events["events"]
    ]
    assert verify(EXAMPLE_CHAIN).returncode == 0


def test_build_then_verify_passes(tmp_path):
    chain = build(tmp_path)
    result = verify(chain)
    assert result.returncode == 0
    assert "校验通过" in result.stdout


def test_tampered_record_field_detected(tmp_path):
    chain = build(tmp_path)
    doc = json.loads(chain.read_text(encoding="utf-8"))
    doc["records"][2]["actor"] = "unknown-actor"
    chain.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    result = verify(chain)
    assert result.returncode == 1
    assert "第 3 条" in result.stdout


def test_reordered_records_detected(tmp_path):
    chain = build(tmp_path)
    doc = json.loads(chain.read_text(encoding="utf-8"))
    doc["records"][1], doc["records"][2] = doc["records"][2], doc["records"][1]
    chain.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    assert verify(chain).returncode == 1


def test_tampered_subject_detected(tmp_path):
    chain = build(tmp_path)
    doc = json.loads(chain.read_text(encoding="utf-8"))
    doc["subject"]["version"] = "v9.9.9"
    chain.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    assert verify(chain).returncode == 1


def test_missing_file_is_param_error(tmp_path):
    result = verify(tmp_path / "no-such-chain.json")
    assert result.returncode == 2
