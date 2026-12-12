"""caseops.platform 集合检查：清单字段齐全，命名过滤器行为确定。

过滤器的核心性质是确定性与自身幂等：同一输入永远同一输出，
已带环境后缀的名字再次过滤不重复追加。
"""
import importlib.util
from pathlib import Path

import pytest
import yaml

from conftest import ANSIBLE_DIR

PLATFORM = ANSIBLE_DIR / "collections" / "ansible_collections" / "caseops" / "platform"
PLUGIN = PLATFORM / "plugins" / "filter" / "caseops_filters.py"


def _load_filter_module():
    spec = importlib.util.spec_from_file_location("caseops_filters", PLUGIN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_galaxy_metadata_is_complete():
    with (PLATFORM / "galaxy.yml").open(encoding="utf-8") as fh:
        galaxy = yaml.safe_load(fh)
    assert galaxy["namespace"] == "caseops"
    assert galaxy["name"] == "platform"
    assert galaxy["version"] == "1.0.0"
    assert galaxy["readme"] == "README.md"
    assert (PLATFORM / galaxy["readme"]).exists()


def test_runtime_requires_current_ansible():
    with (PLATFORM / "meta" / "runtime.yml").open(encoding="utf-8") as fh:
        runtime = yaml.safe_load(fh)
    assert runtime["requires_ansible"] == ">=2.22"


def test_filter_is_registered():
    module = _load_filter_module()
    assert "caseops_name" in module.FilterModule().filters()


@pytest.mark.parametrize(
    "key, env, expected",
    [
        ("caseapp", "prod", "caseapp-prod"),
        ("caseapp", "staging", "caseapp-staging"),
        ("Case App", "PROD", "case-app-prod"),
        ("caseapp-prod", "prod", "caseapp-prod"),
        ("mw_cache", "dev", "mw-cache-dev"),
    ],
)
def test_filter_derives_deterministic_names(key, env, expected):
    module = _load_filter_module()
    assert module.caseops_name(key, env) == expected
    # 自身幂等：对结果再次过滤不改变名字
    assert module.caseops_name(expected, env) == expected


def test_filter_rejects_empty_parts():
    module = _load_filter_module()
    with pytest.raises(ValueError):
        module.caseops_name("", "prod")
    with pytest.raises(ValueError):
        module.caseops_name("caseapp", "  ")
