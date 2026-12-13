"""供应链证明与准入验证策略的结构断言（第 21 章）。

核对三件事：两份证明样例（SLSA provenance 与 CycloneDX SBOM）
的主体摘要一致且形态合规；Kyverno 验证策略的签名身份约束与
两份证明的 predicateType 和证明样例逐项对应；摘要形态规则在
位。全部为离线结构断言，不连集群、不调外部验证服务。
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
SIGNING = REPO / "security" / "signing"
KYVERNO = REPO / "security" / "policies" / "kyverno"

EXPECTED_DIGEST = (
    "9f2c41aa07b6d3e5f18a2c94b0d77e51a3c6d2b8f04e5a6971c83d2e6f5a4b3c2"
)
EXPECTED_SUBJECT = (
    "https://gitlab.example.com/johngai19/caseapp//.gitlab-ci.yml@refs/tags/*"
)
EXPECTED_ISSUER = "https://gitlab.example.com"


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def verify_policy() -> dict:
    docs = [
        d
        for d in yaml.safe_load_all(
            (KYVERNO / "verify-images.yaml").read_text(encoding="utf-8")
        )
        if d
    ]
    assert len(docs) == 1
    return docs[0]


def test_provenance_statement_shape():
    stmt = load_json(SIGNING / "provenance-caseapp.intoto.json")
    assert stmt["_type"] == "https://in-toto.io/Statement/v1"
    assert stmt["predicateType"] == "https://slsa.dev/provenance/v1"
    subject = stmt["subject"][0]
    assert subject["digest"]["sha256"] == EXPECTED_DIGEST
    predicate = stmt["predicate"]
    builder_id = predicate["runDetails"]["builder"]["id"]
    assert "gitlab.example.com/johngai19/caseapp" in builder_id
    assert "pipelines" in builder_id
    deps = predicate["buildDefinition"]["resolvedDependencies"]
    git_deps = [d for d in deps if d["uri"].startswith("git+")]
    assert git_deps and len(git_deps[0]["digest"]["gitCommit"]) == 40


def test_sbom_statement_shape_and_subject_alignment():
    stmt = load_json(SIGNING / "sbom-caseapp.intoto.json")
    assert stmt["predicateType"] == "https://cyclonedx.org/bom"
    # SBOM 证明与构建证明必须指向同一制品摘要，否则两份证明
    # 描述的不是同一个对象。
    assert stmt["subject"][0]["digest"]["sha256"] == EXPECTED_DIGEST
    predicate = stmt["predicate"]
    assert predicate["bomFormat"] == "CycloneDX"
    assert predicate["metadata"]["tools"][0]["name"] == "Syft"
    assert predicate["components"], "SBOM 至少登记一个组件"


def test_verify_images_policy_identity_binding():
    policy = verify_policy()
    assert policy["spec"]["failurePolicy"] == "Fail"
    assert policy["spec"]["validationFailureAction"] == "Enforce"
    rules = {r["name"]: r for r in policy["spec"]["rules"]}
    verify_rule = rules["verify-signature-and-attestations"]
    blocks = verify_rule["verifyImages"]
    assert len(blocks) == 1
    block = blocks[0]
    assert block["verifyDigest"] is True
    attestor = block["attestors"][0]["entries"][0]["keyless"]
    assert attestor["subject"] == EXPECTED_SUBJECT
    assert attestor["issuer"] == EXPECTED_ISSUER
    assert "rekor" in attestor


def test_verify_images_attestation_types_match_samples():
    policy = verify_policy()
    rules = {r["name"]: r for r in policy["spec"]["rules"]}
    block = rules["verify-signature-and-attestations"]["verifyImages"][0]
    attested_types = {a["predicateType"] for a in block["attestations"]}
    sample_types = {
        load_json(SIGNING / "provenance-caseapp.intoto.json")["predicateType"],
        load_json(SIGNING / "sbom-caseapp.intoto.json")["predicateType"],
    }
    # 策略要求的证明类型与仓内样例的证明类型必须同集：策略要求
    # 而流水线不产出的证明会让全部准入失败，反之则形同未要求。
    assert attested_types == sample_types


def test_require_digest_form_rule():
    policy = verify_policy()
    rules = {r["name"]: r for r in policy["spec"]["rules"]}
    pattern = rules["require-digest-form"]["validate"]["pattern"]
    images = [c["image"] for c in pattern["spec"]["containers"]]
    assert images == ["*@sha256:*"]
