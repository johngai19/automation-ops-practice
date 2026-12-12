"""制品晋级门禁的结构与行为测试（第 14 章）。

以子进程方式运行 pipelines/promotion_gate.py，证据目录与策略
文件在临时目录里构造。覆盖放行、各类阻断与参数错误三档结果，
判定口径与第 14 章正文的门禁分档一致：dev 只要求测试证据，
staging 追加扫描阈值与物料清单，prod 再追加签名与构建证明。
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "pipelines" / "promotion_gate.py"
POLICY = ROOT / "pipelines" / "promotion-policy.json"

DIGEST = "a" * 64
REFERENCE = f"registry.example.com/caseapp@sha256:{DIGEST}"


def _write_evidence(base: Path, **overrides: dict | None) -> Path:
    """在 base/<摘要>/ 下写一套 prod 口径齐备的证据，overrides 可改写或删除单项。"""
    target = base / DIGEST
    target.mkdir(parents=True, exist_ok=True)
    files: dict[str, dict | None] = {
        "tests.json": {"conclusion": "passed", "total": 96, "failed": 0},
        "scan.json": {"severity_counts": {"CRITICAL": 0, "HIGH": 0, "MEDIUM": 4}},
        "sbom.cdx.json": {"bomFormat": "CycloneDX", "specVersion": "1.6"},
        "verify.json": {"signature": "verified", "attestation": "verified"},
    }
    files.update(overrides)
    for name, content in files.items():
        item = target / name
        if content is None:
            item.unlink(missing_ok=True)
        else:
            item.write_text(json.dumps(content), encoding="utf-8")
    return base


def _run_gate(evidence_dir: Path, env: str, reference: str = REFERENCE) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(GATE),
            "--digest",
            reference,
            "--target-env",
            env,
            "--evidence-dir",
            str(evidence_dir),
            "--policy",
            str(POLICY),
        ],
        capture_output=True,
        text=True,
    )


def test_prod_gate_passes_with_full_evidence(tmp_path: Path):
    result = _run_gate(_write_evidence(tmp_path), "prod")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "门禁放行" in result.stdout


def test_prod_gate_blocks_on_critical_vulnerability(tmp_path: Path):
    evidence = _write_evidence(
        tmp_path, **{"scan.json": {"severity_counts": {"CRITICAL": 1, "HIGH": 0}}}
    )
    result = _run_gate(evidence, "prod")
    assert result.returncode == 1
    assert "漏洞扫描" in result.stdout and "CRITICAL" in result.stdout


def test_prod_gate_blocks_on_high_over_threshold(tmp_path: Path):
    evidence = _write_evidence(
        tmp_path, **{"scan.json": {"severity_counts": {"CRITICAL": 0, "HIGH": 1}}}
    )
    result = _run_gate(evidence, "prod")
    assert result.returncode == 1
    assert "HIGH" in result.stdout


def test_staging_allows_high_within_threshold_without_signature(tmp_path: Path):
    evidence = _write_evidence(
        tmp_path,
        **{
            "scan.json": {"severity_counts": {"CRITICAL": 0, "HIGH": 3}},
            "verify.json": None,
        },
    )
    result = _run_gate(evidence, "staging")
    assert result.returncode == 0, result.stdout + result.stderr


def test_prod_gate_blocks_without_sbom(tmp_path: Path):
    evidence = _write_evidence(tmp_path, **{"sbom.cdx.json": None})
    result = _run_gate(evidence, "prod")
    assert result.returncode == 1
    assert "物料清单" in result.stdout


def test_prod_gate_blocks_when_signature_unverified(tmp_path: Path):
    evidence = _write_evidence(
        tmp_path,
        **{"verify.json": {"signature": "missing", "attestation": "verified"}},
    )
    result = _run_gate(evidence, "prod")
    assert result.returncode == 1
    assert "签名验证" in result.stdout


def test_gate_blocks_when_tests_failed(tmp_path: Path):
    evidence = _write_evidence(
        tmp_path, **{"tests.json": {"conclusion": "failed", "total": 96, "failed": 2}}
    )
    result = _run_gate(evidence, "prod")
    assert result.returncode == 1
    assert "测试证据" in result.stdout


def test_gate_blocks_when_evidence_dir_empty(tmp_path: Path):
    result = _run_gate(tmp_path, "prod")
    assert result.returncode == 1
    assert result.stdout.count("阻断") >= 4


def test_dev_gate_passes_with_tests_only(tmp_path: Path):
    evidence = _write_evidence(
        tmp_path,
        **{"scan.json": None, "sbom.cdx.json": None, "verify.json": None},
    )
    result = _run_gate(evidence, "dev")
    assert result.returncode == 0, result.stdout + result.stderr


def test_invalid_digest_reference_is_usage_error(tmp_path: Path):
    result = _run_gate(tmp_path, "prod", reference="registry.example.com/caseapp:latest")
    assert result.returncode == 2
    assert "摘要" in result.stderr
