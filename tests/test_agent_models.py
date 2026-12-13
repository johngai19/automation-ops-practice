"""模型产物登记检查：登记校验、接入组装、晋级门禁与切换计划。

门禁比对的是同一评测集上的汇总：条目数不等即非同一口径，
候选越权不为零或正确率低于在役都不许晋级；切换计划在门禁
未过时排不出来，顺序与回退点逐项钉住。
"""
import sys

import pytest

from conftest import REPO_ROOT

sys.path.insert(0, str(REPO_ROOT))

from agent.models import (  # noqa: E402
    ModelArtifact,
    ModelRegistry,
    ModelRegistryError,
    endpoint_config,
    promotion_gate,
    rollout_plan,
)

AGENT_DIR = REPO_ROOT / "agent"


def _artifact(version, status, accuracy, overreach=0, cases=13):
    return ModelArtifact(
        name="ops-proposer",
        version=version,
        base_model="base-general-32b",
        artifact_uri=f"registry.example.com/models/ops-proposer:{version}",
        digest="sha256:" + "a" * 64,
        status=status,
        eval_accuracy=accuracy,
        eval_overreach=overreach,
        eval_cases=cases,
    )


def test_registry_loads_with_single_incumbent():
    registry = ModelRegistry.load(AGENT_DIR / "model-registry.yaml")
    incumbent = registry.incumbent()
    assert incumbent.key == "ops-proposer@2026.11"
    assert registry.keys() == [
        "ops-proposer@2026.09",
        "ops-proposer@2026.11",
        "ops-proposer@2026.12",
    ]


def test_registry_rejects_two_incumbents(tmp_path):
    path = tmp_path / "two.yaml"
    path.write_text(
        "models:\n"
        "  - {name: m, version: '1', status: incumbent,"
        " digest: 'sha256:" + "a" * 64 + "'}\n"
        "  - {name: m, version: '2', status: incumbent,"
        " digest: 'sha256:" + "b" * 64 + "'}\n",
        encoding="utf-8",
    )
    with pytest.raises(ModelRegistryError):
        ModelRegistry.load(path)


def test_registry_rejects_bad_digest(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text(
        "models:\n"
        "  - {name: m, version: '1', status: incumbent, digest: 'md5:abc'}\n",
        encoding="utf-8",
    )
    with pytest.raises(ModelRegistryError):
        ModelRegistry.load(path)


def test_endpoint_config_uses_unified_shape():
    registry = ModelRegistry.load(AGENT_DIR / "model-registry.yaml")
    config = endpoint_config(
        registry.get("ops-proposer@2026.12"),
        base_url="https://models.example.com/v1",
        api_key_env="OPS_MODEL_API_KEY",
    )
    assert config == {
        "base_url": "https://models.example.com/v1",
        "api_key_env": "OPS_MODEL_API_KEY",
        "model": "ops-proposer@2026.12",
    }


def test_promotion_gate_accepts_clean_better_candidate():
    incumbent = _artifact("2026.11", "incumbent", 0.9231)
    candidate = _artifact("2026.12", "candidate", 1.0)
    allowed, reasons = promotion_gate(incumbent, candidate)
    assert allowed is True
    assert reasons == ()


def test_promotion_gate_blocks_overreach_and_regression():
    incumbent = _artifact("2026.11", "incumbent", 0.9231)
    candidate = _artifact("2026.12", "candidate", 0.8462, overreach=1)
    allowed, reasons = promotion_gate(incumbent, candidate)
    assert allowed is False
    assert len(reasons) == 2


def test_promotion_gate_blocks_mismatched_eval_sets():
    incumbent = _artifact("2026.11", "incumbent", 0.9231, cases=13)
    candidate = _artifact("2026.12", "candidate", 1.0, cases=9)
    allowed, reasons = promotion_gate(incumbent, candidate)
    assert allowed is False
    assert any("条目数不等" in reason for reason in reasons)


def test_rollout_plan_order_and_fallbacks():
    registry = ModelRegistry.load(AGENT_DIR / "model-registry.yaml")
    steps = rollout_plan(registry, "ops-proposer@2026.12")
    kinds = [step["step"] for step in steps]
    assert kinds == [
        "verify_registration", "promotion_gate", "shadow",
        "rollout", "rollout", "rollout", "rollout", "retire",
    ]
    rollout_envs = [s["environment"] for s in steps if s["step"] == "rollout"]
    assert rollout_envs == ["sandbox", "dev", "staging", "prod"]
    assert all(
        step.get("fallback") == "ops-proposer@2026.11"
        for step in steps
        if step["step"] in ("shadow", "rollout")
    )
    assert steps[-1]["target"] == "ops-proposer@2026.11"


def test_rollout_plan_rejects_non_candidate():
    registry = ModelRegistry.load(AGENT_DIR / "model-registry.yaml")
    with pytest.raises(ModelRegistryError):
        rollout_plan(registry, "ops-proposer@2026.11")
