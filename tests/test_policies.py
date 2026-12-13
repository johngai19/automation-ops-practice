"""策略即代码的结构断言（第 22 章）。

核对 Kyverno 基线策略的两条规则在位且为 Enforce；核对
Gatekeeper 模板与约束实例的配对关系：约束的 kind 与模板声明
的 CRD kind 一致、模板 Rego 同时含仓库前缀与摘要形态两条判
定、约束参数登记的仓库前缀与验证策略的镜像范围一致。
"""

from __future__ import annotations

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
POLICIES = REPO / "security" / "policies"


def load_docs(path: Path) -> list[dict]:
    return [
        d for d in yaml.safe_load_all(path.read_text(encoding="utf-8")) if d
    ]


def baseline_policies() -> dict[str, dict]:
    docs = load_docs(POLICIES / "kyverno" / "baseline-policies.yaml")
    return {d["metadata"]["name"]: d for d in docs}


def test_require_labels_policy():
    policy = baseline_policies()["case-require-labels"]
    assert policy["spec"]["validationFailureAction"] == "Enforce"
    rule = policy["spec"]["rules"][0]
    labels = rule["validate"]["pattern"]["metadata"]["labels"]
    assert set(labels) == {"owner", "env", "app"}


def test_pod_security_baseline_policy():
    policy = baseline_policies()["case-pod-security-baseline"]
    assert policy["spec"]["validationFailureAction"] == "Enforce"
    rule = policy["spec"]["rules"][0]
    pattern = rule["validate"]["pattern"]["spec"]
    assert pattern["=(hostNetwork)"] is False
    assert pattern["=(hostPID)"] is False
    assert pattern["securityContext"]["runAsNonRoot"] is True
    container = pattern["containers"][0]["=(securityContext)"]
    assert container["=(privileged)"] is False
    assert container["=(allowPrivilegeEscalation)"] is False


def test_gatekeeper_template_shape():
    template = load_docs(
        POLICIES / "gatekeeper" / "constrainttemplate-registry-digest.yaml"
    )[0]
    assert template["kind"] == "ConstraintTemplate"
    crd_kind = template["spec"]["crd"]["spec"]["names"]["kind"]
    assert crd_kind == "K8sCaseRegistryDigest"
    rego = template["spec"]["targets"][0]["rego"]
    assert "violation" in rego
    assert "@sha256:" in rego
    assert "input.parameters.registries" in rego


def test_gatekeeper_constraint_matches_template():
    constraint = load_docs(
        POLICIES / "gatekeeper" / "constraint-registry-digest.yaml"
    )[0]
    template = load_docs(
        POLICIES / "gatekeeper" / "constrainttemplate-registry-digest.yaml"
    )[0]
    assert constraint["kind"] == template["spec"]["crd"]["spec"]["names"]["kind"]
    assert constraint["spec"]["enforcementAction"] == "deny"
    registries = constraint["spec"]["parameters"]["registries"]
    assert registries == [
        "registry.example.com/caseapp",
        "registry-east.example.com/caseapp",
        "registry-west.example.com/caseapp",
    ]
    namespaces = set(constraint["spec"]["match"]["namespaces"])
    assert namespaces == {"caseapp-dev", "caseapp-staging", "caseapp-prod"}


def test_registry_scope_consistent_with_verify_policy():
    # 约束允许的仓库前缀必须与镜像验证策略的 imageReferences
    # 同范围：准入一条要求来自案例库、另一条却对案例库之外的
    # 镜像做签名验证时，两条策略的适用面错位。
    verify_docs = load_docs(POLICIES / "kyverno" / "verify-images.yaml")
    rules = {r["name"]: r for r in verify_docs[0]["spec"]["rules"]}
    refs = rules["verify-signature-and-attestations"]["verifyImages"][0][
        "imageReferences"
    ]
    constraint = load_docs(
        POLICIES / "gatekeeper" / "constraint-registry-digest.yaml"
    )[0]
    registries = constraint["spec"]["parameters"]["registries"]
    assert [r.rstrip("*") for r in refs] == registries
