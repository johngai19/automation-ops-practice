"""存量清单迁移工具检查：转换结构正确、冲突必报错、未分类必报告。"""
import importlib.util
from pathlib import Path

import pytest

from conftest import REPO_ROOT

TOOL = REPO_ROOT / "tools" / "migrate_inventory.py"
FIXTURE = REPO_ROOT / "tools" / "fixtures" / "legacy" / "hosts.ini"


def _load_tool():
    spec = importlib.util.spec_from_file_location("migrate_inventory", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_fixture_converts_to_layered_inventory():
    tool = _load_tool()
    legacy = tool.parse_ini(FIXTURE.read_text(encoding="utf-8"))
    result = tool.convert(legacy)
    assert result.unclassified == []

    children = result.inventory["all"]["children"]
    assert sorted(children) == ["app", "dev", "middleware", "prod", "staging"]
    assert sorted(children["prod"]["hosts"]) == [
        "prod-app-01",
        "prod-app-02",
        "prod-mw-01",
        "prod-mw-02",
    ]
    assert children["prod"]["hosts"]["prod-app-01"] == {"ansible_host": "192.0.2.31"}
    assert sorted(children["middleware"]["hosts"]) == [
        "dev-mw-01",
        "prod-mw-01",
        "prod-mw-02",
        "stg-mw-01",
    ]


def test_host_vars_are_extracted_separately():
    tool = _load_tool()
    legacy = tool.parse_ini(FIXTURE.read_text(encoding="utf-8"))
    extra = tool.host_vars_of(legacy)
    # 只有 prod-app-01 带行尾变量，数值被还原为整数
    assert extra == {"prod-app-01": {"log_retention_days": 45}}


def test_conflicting_values_are_rejected():
    tool = _load_tool()
    text = (
        "[app]\n"
        "prod-app-01 ansible_host=192.0.2.31 log_retention_days=45\n"
        "prod-app-01 ansible_host=192.0.2.31 log_retention_days=30\n"
    )
    with pytest.raises(tool.MigrationError):
        tool.parse_ini(text)


def test_unclassifiable_hosts_are_reported():
    tool = _load_tool()
    legacy = tool.parse_ini("[misc]\njumpserver ansible_host=192.0.2.5\n")
    result = tool.convert(legacy)
    assert result.unclassified == ["jumpserver"]


def test_type_coercion_rules():
    """类型还原的边界：纯整数转数值，其余形态保持字符串。"""
    tool = _load_tool()
    assert tool._coerce("true") is True
    assert tool._coerce("yes") is True
    assert tool._coerce("false") is False
    assert tool._coerce("45") == 45
    assert tool._coerce("0") == 0
    assert tool._coerce("-3") == -3
    # 前导零的数字串是编号语义，保持字符串
    assert tool._coerce("045") == "045"
    assert tool._coerce("007") == "007"
    # 小数点形态一律保持字符串，版本号 1.20 不得变成浮点 1.2
    assert tool._coerce("1.20") == "1.20"
    assert tool._coerce("2.5") == "2.5"
    assert tool._coerce("INFO") == "INFO"


def test_range_pattern_hosts_are_unclassified():
    """INI 的区间写法（web[01:03]）不展开：整串按主机名处理，
    不符合命名编码，进未分类报告，等人逐台登记后另行处理。"""
    tool = _load_tool()
    legacy = tool.parse_ini("[app]\nweb[01:03] ansible_host=192.0.2.41\n")
    result = tool.convert(legacy)
    assert result.unclassified == ["web[01:03]"]


def test_converted_inventory_loads_with_ansible(ansible_inventory, tmp_path):
    """转换产物与案例清单同构：写成 YAML 后 ansible-inventory 可以直接加载。"""
    import json

    import yaml

    from conftest import run_cmd

    tool = _load_tool()
    legacy = tool.parse_ini(FIXTURE.read_text(encoding="utf-8"))
    result = tool.convert(legacy)
    out = tmp_path / "hosts.yml"
    out.write_text(
        yaml.safe_dump(result.inventory, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    loaded = run_cmd([ansible_inventory, "-i", str(out), "--list"], cwd=tmp_path)
    assert loaded.returncode == 0, loaded.stdout + loaded.stderr
    parsed = json.loads(loaded.stdout)
    assert "prod-app-01" in parsed["_meta"]["hostvars"]
    assert parsed["_meta"]["hostvars"]["prod-app-01"]["ansible_host"] == "192.0.2.31"
