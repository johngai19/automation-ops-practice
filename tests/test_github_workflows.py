"""GitHub Actions 工作流的结构测试（第 13 章）。

核对仓内三份工作流可解析、动作引用与钉版清单一致、工作流级
权限保持最小、OIDC 与证明权限只授予需要它们的作业、部署作业
的环境与依赖关系在位，以及 OIDC 信任策略与部署脚本护栏。
测试不连真实平台与运行器。
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
GITHUB_DIR = ROOT / "pipelines" / "github"
WORKFLOWS = ("config-ci.yml", "promote.yml", "release.yml")


def _yaml(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _trigger(data: dict) -> dict:
    # PyYAML 按 YAML 1.1 把 on 解析为布尔 True 键
    return data.get("on", data.get(True))


def _used_actions(data: dict) -> list[str]:
    refs = []
    for job in data["jobs"].values():
        for step in job.get("steps", []):
            uses = step.get("uses")
            if uses:
                refs.append(uses)
    return refs


def test_workflows_parse_and_have_jobs():
    for name in WORKFLOWS:
        data = _yaml(GITHUB_DIR / name)
        assert data.get("jobs"), f"{name} 应含作业定义"
        assert _trigger(data) is not None, f"{name} 应声明触发条件"


def test_workflow_level_permissions_are_read_only():
    for name in WORKFLOWS:
        data = _yaml(GITHUB_DIR / name)
        assert data.get("permissions") == {"contents": "read"}, (
            f"{name} 的工作流级权限应只有 contents: read"
        )


def test_action_refs_match_manifest():
    manifest = _yaml(ROOT / "pipelines" / "actions-manifest.yaml")
    registered = {entry["name"]: entry["version"] for entry in manifest["actions"]}
    for name in WORKFLOWS:
        data = _yaml(GITHUB_DIR / name)
        for ref in _used_actions(data):
            action, _, version = ref.partition("@")
            assert action in registered, f"{name} 引用了未登记动作 {action}"
            major = re.match(r"v\d+", version)
            assert major and registered[action].startswith(major.group(0)), (
                f"{name} 中 {ref} 的主版本与清单登记 {registered[action]} 不一致"
            )


def test_release_oidc_and_attestation_permissions_are_scoped():
    release = _yaml(GITHUB_DIR / "release.yml")
    build = release["jobs"]["build"]
    assert build["permissions"]["id-token"] == "write"
    assert build["permissions"]["attestations"] == "write"

    deploy = release["jobs"]["deploy-staging"]
    assert "attestations" not in deploy.get("permissions", {}), (
        "部署作业不应持有证明生成权限"
    )
    assert deploy["environment"]["name"] == "staging"
    assert deploy["needs"] == "build"
    assert deploy["runs-on"] == ["case-linux"]


def test_release_trigger_covers_tags_and_manual():
    release = _yaml(GITHUB_DIR / "release.yml")
    trigger = _trigger(release)
    assert "v*" in trigger["push"]["tags"]
    assert "workflow_dispatch" in trigger
    assert release["concurrency"]["cancel-in-progress"] is False


def test_oidc_trust_policy_conditions():
    policy = json.loads(
        (GITHUB_DIR / "oidc-trust-policy.json").read_text(encoding="utf-8")
    )
    statement = policy["Statement"][0]
    assert statement["Action"] == "sts:AssumeRoleWithWebIdentity"
    condition = statement["Condition"]
    aud = condition["StringEquals"]["token.actions.githubusercontent.com:aud"]
    assert aud == "case-deploy"
    sub = condition["StringLike"]["token.actions.githubusercontent.com:sub"]
    assert "environment:staging" in sub
    assert "ref:refs/heads/*" not in sub, "信任策略不应放行任意分支"


def test_deploy_with_token_guards(tmp_path):
    script = str(GITHUB_DIR / "deploy-with-token.sh")

    def run(*args: str, token: str | None = None) -> subprocess.CompletedProcess:
        env = None
        if token is not None:
            import os

            env = {**os.environ, "DEPLOY_TOKEN": token}
        return subprocess.run(
            ("sh", script, *args), capture_output=True, text=True, env=env
        )

    assert run().returncode == 2
    assert run("qa", "pkg.tar.gz").returncode == 2
    assert run("staging", "pkg.tar.gz").returncode == 1  # 未注入令牌
    package = tmp_path / "pkg.tar.gz"
    package.write_bytes(b"case")
    assert run("staging", str(package)).returncode == 1  # 令牌缺失先于文件检查
    missing = run("staging", str(tmp_path / "none.tar.gz"), token="t")
    assert missing.returncode == 1  # 令牌在位但发布包不存在
