"""流水线自身安全加固的结构断言（第 15 章）。

把第 15 章的加固口径写成仓内可执行的断言：GitHub 侧工作流的
权限收口、动作钉版登记、脚本注入面与高权触发的排除；GitLab
侧生产部署的人工门与阶段顺序；发布工作流的证明权限作用域。
断言只读定义文件，不连真实平台。
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
PIPELINES = ROOT / "pipelines"
GITHUB_WORKFLOWS = ("config-ci.yml", "promote.yml", "release.yml")

# 不可信上下文：事件负载与拉取请求来源字段。它们出现在 run 脚本
# 正文里即构成注入面（第 15 章 15.3 节），出现在 if 条件里求值
# 不进入 shell，不在此列。
UNTRUSTED_PATTERNS = ("${{ github.event.", "${{ github.head_ref")


def _yaml(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _run_scripts(text: str) -> list[str]:
    """提取 YAML 文本中 run 步骤的脚本文本（单行与块标量两种形态）。"""
    scripts: list[str] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        match = re.match(r"^(\s*)-?\s*run:\s*(.*)$", line)
        if match:
            indent, rest = len(match.group(1)), match.group(2).strip()
            if rest in ("|", ">", "|-", ">-", "|+", ">+"):
                block: list[str] = []
                i += 1
                while i < len(lines) and (
                    not lines[i].strip() or len(lines[i]) - len(lines[i].lstrip()) > indent
                ):
                    block.append(lines[i])
                    i += 1
                scripts.append("\n".join(block))
                continue
            scripts.append(rest)
        i += 1
    return scripts


def test_github_workflows_declare_least_privilege_top_permissions():
    for name in GITHUB_WORKFLOWS:
        workflow = _yaml(PIPELINES / "github" / name)
        permissions = workflow.get("permissions")
        assert isinstance(permissions, dict), f"{name} 缺工作流级 permissions 声明"
        assert permissions.get("contents") == "read", f"{name} 的 contents 权限应为 read"


def test_no_workflow_grants_broad_write_permissions():
    for name in GITHUB_WORKFLOWS:
        text = (PIPELINES / "github" / name).read_text(encoding="utf-8")
        assert "write-all" not in text, f"{name} 出现 write-all"
        assert "contents: write" not in text, f"{name} 出现 contents: write"


def test_action_references_registered_in_manifest():
    manifest = _yaml(PIPELINES / "actions-manifest.yaml")
    registered = {entry["name"] for entry in manifest["actions"]}
    used: set[str] = set()
    for name in GITHUB_WORKFLOWS:
        text = (PIPELINES / "github" / name).read_text(encoding="utf-8")
        used.update(re.findall(r"uses:\s*(actions/[\w.-]+)@", text))
    assert used, "工作流中应至少引用一个官方动作"
    assert used <= registered, f"未登记的动作引用：{used - registered}"


def test_run_scripts_do_not_interpolate_untrusted_contexts():
    for name in GITHUB_WORKFLOWS:
        text = (PIPELINES / "github" / name).read_text(encoding="utf-8")
        for script in _run_scripts(text):
            for pattern in UNTRUSTED_PATTERNS:
                assert pattern not in script, f"{name} 的 run 脚本直拼不可信上下文：{pattern}"


def test_no_high_privilege_pull_request_target_trigger():
    for name in GITHUB_WORKFLOWS:
        text = (PIPELINES / "github" / name).read_text(encoding="utf-8")
        assert "pull_request_target" not in text, f"{name} 不应使用 pull_request_target"


def test_release_attestation_permissions_scoped_to_build_job():
    workflow = _yaml(PIPELINES / "github" / "release.yml")
    top = workflow["permissions"]
    assert "id-token" not in top and "attestations" not in top, "证明权限不应放在工作流级"
    build_permissions = workflow["jobs"]["build"]["permissions"]
    assert build_permissions.get("id-token") == "write"
    assert build_permissions.get("attestations") == "write"
    assert build_permissions.get("contents") == "read"


def test_gitlab_production_deploy_requires_manual_gate():
    pipeline = _yaml(PIPELINES / "gitlab" / "app" / ".gitlab-ci.yml")
    stages = pipeline["stages"]
    assert stages.index("verify") < stages.index("deploy"), "校验阶段应在部署阶段之前"
    production = pipeline["deploy:production"]
    whens = [rule.get("when") for rule in production["rules"] if rule.get("when")]
    assert "manual" in whens, "生产部署应至少有一个 manual 分支"
    assert set(whens) <= {"manual", "never"}, (
        "生产部署的规则分支只许 manual 放行或 never 兜底，不应有自动执行分支"
    )
    assert production["environment"]["name"] == "production"
