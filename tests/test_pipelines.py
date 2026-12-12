"""流水线定义的结构测试（第 11、12 章）。

核对两条平台的定义文件可解析、关键结构在位，配套脚本的
参数护栏行为与正文口径一致。测试不连真实平台与执行器。
"""

from __future__ import annotations

import subprocess
import tomllib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
PIPELINES = ROOT / "pipelines"


def _yaml(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _run(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, cwd=cwd)


def test_github_workflows_parse_and_structure():
    config_ci = _yaml(PIPELINES / "github" / "config-ci.yml")
    assert "jobs" in config_ci and config_ci["jobs"], "config-ci 应含作业定义"

    promote = _yaml(PIPELINES / "github" / "promote.yml")
    # PyYAML 按 YAML 1.1 把 on 解析为布尔 True 键
    trigger = promote.get("on", promote.get(True))
    assert trigger is not None and "workflow_dispatch" in trigger
    options = trigger["workflow_dispatch"]["inputs"]["target_env"]["options"]
    assert "prod" in options
    assert "promote-prod" in promote["jobs"]


def test_runner_scale_set_values_parse():
    values = _yaml(PIPELINES / "github" / "runner-scale-set-values.yaml")
    assert "githubConfigUrl" in values


def test_actions_manifest_entries_have_full_sha():
    manifest = _yaml(PIPELINES / "actions-manifest.yaml")
    entries = manifest["actions"]
    assert len(entries) >= 3
    for entry in entries:
        sha = entry["sha"]
        assert len(sha) == 40 and all(c in "0123456789abcdef" for c in sha), (
            f"{entry['name']} 的 SHA 不是完整 40 位十六进制"
        )


def test_gitlab_ci_files_parse_and_have_stages():
    for rel in ("gitlab/config-ci.yml", "gitlab/app/.gitlab-ci.yml",
                "gitlab/config/.gitlab-ci.yml"):
        data = _yaml(PIPELINES / rel)
        assert data.get("stages"), f"{rel} 应声明 stages"


def test_gitlab_app_pipeline_references_deploy_scripts():
    text = (PIPELINES / "gitlab" / "app" / ".gitlab-ci.yml").read_text(encoding="utf-8")
    for script in ("check-structure.sh", "verify-image.sh", "scan-image.sh",
                   "deploy.sh", "teardown.sh"):
        assert script in text, f"应用流水线应引用 {script}"


def test_runner_config_toml_parses():
    with (PIPELINES / "gitlab" / "runner" / "config.toml").open("rb") as fh:
        data = tomllib.load(fh)
    assert "runners" in data or "concurrent" in data


def test_shell_scripts_syntax():
    scripts = sorted(PIPELINES.rglob("*.sh"))
    assert scripts, "pipelines 下应有 shell 脚本"
    for script in scripts:
        result = _run("sh", "-n", str(script))
        assert result.returncode == 0, f"{script} 语法错误：{result.stderr}"


def test_check_evidence_missing_and_complete(tmp_path):
    script = PIPELINES / "check_evidence.py"
    sha = "a" * 40
    result = _run("python3", str(script), "--sha", sha,
                  "--evidence-dir", str(tmp_path))
    assert result.returncode == 1 and "缺失证据" in result.stdout

    target = tmp_path / sha
    target.mkdir()
    for name in ("syntax.json", "lint.json", "tests.json", "molecule.json"):
        (target / name).write_text("{}", encoding="utf-8")
    result = _run("python3", str(script), "--sha", sha,
                  "--evidence-dir", str(tmp_path))
    assert result.returncode == 0

    result = _run("python3", str(script), "--sha", "abc",
                  "--evidence-dir", str(tmp_path))
    assert result.returncode == 2


def test_promote_batch_argument_guards():
    script = str(PIPELINES / "promote_batch.sh")
    assert _run("sh", script).returncode == 2
    assert _run("sh", script, "--env", "prod", "--batch", "9").returncode == 2


def test_gitlab_script_argument_guards():
    apply_check = str(PIPELINES / "gitlab" / "config" / "ci" / "apply-and-check.sh")
    assert _run("sh", apply_check, "qa").returncode == 2

    teardown = str(PIPELINES / "gitlab" / "app" / "teardown.sh")
    assert _run("sh", teardown, "production").returncode == 1

    verify = str(PIPELINES / "gitlab" / "app" / "ci" / "verify-image.sh")
    assert _run("sh", verify, "registry.example.com/app:latest").returncode == 1
    assert _run("sh", verify, "registry.example.com/app@sha256:abcd").returncode == 1
