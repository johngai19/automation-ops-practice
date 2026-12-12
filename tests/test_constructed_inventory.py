"""constructed 清单插件检查：分组由主机属性在加载期推导，形态可断言。

演示目录 inventories/constructed 只给主机属性（case_env、case_func），
环境与职能两个维度的分组由插件按 keyed_groups 推导。断言三件事：
推导出的分组与静态清单同名同成员；属性缺失的主机在该维度静默漏
分组（strict 不拦，靠成员完整性断言补检查）；文件处理顺序颠倒
（插件先于基础清单）时推导不出分组——顺序是配置的一部分。
"""
import json
import shutil
from pathlib import Path

from conftest import ANSIBLE_DIR, run_cmd

CONSTRUCTED_DIR = ANSIBLE_DIR / "inventories" / "constructed"


def _list_inventory(ansible_inventory, source):
    result = run_cmd(
        [ansible_inventory, "-i", str(source), "--list"],
        cwd=ANSIBLE_DIR,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(result.stdout)


def test_keyed_groups_match_static_inventory(ansible_inventory):
    parsed = _list_inventory(ansible_inventory, CONSTRUCTED_DIR)
    assert sorted(parsed["prod"]["hosts"]) == ["prod-app-01", "prod-mw-01"]
    assert sorted(parsed["app"]["hosts"]) == [
        "dev-app-01",
        "prod-app-01",
        "stg-app-01",
    ]
    assert sorted(parsed["middleware"]["hosts"]) == ["dev-mw-01", "prod-mw-01"]
    assert sorted(parsed["dev"]["hosts"]) == ["dev-app-01", "dev-mw-01"]
    assert parsed["staging"]["hosts"] == ["stg-app-01"]
    # 组名不得带分隔符下划线前缀
    assert "_prod" not in parsed and "_app" not in parsed


ENV_GROUPS = ("dev", "staging", "prod")
FUNC_GROUPS = ("app", "middleware")


def _membership_complete(parsed) -> bool:
    """完整性判据：每台主机恰好属于一个环境组与一个职能组。"""
    hosts = set(parsed["_meta"]["hostvars"])
    for host in hosts:
        in_env = sum(host in parsed.get(g, {}).get("hosts", []) for g in ENV_GROUPS)
        in_func = sum(host in parsed.get(g, {}).get("hosts", []) for g in FUNC_GROUPS)
        if in_env != 1 or in_func != 1:
            return False
    return True


def test_membership_check_passes_on_demo_inventory(ansible_inventory):
    parsed = _list_inventory(ansible_inventory, CONSTRUCTED_DIR)
    assert _membership_complete(parsed)


def test_missing_attribute_silently_skips_dimension(ansible_inventory, tmp_path):
    """缺 case_func 的主机只进环境组，不报错——完整性断言负责拦住它。"""
    workdir = tmp_path / "inv"
    workdir.mkdir()
    shutil.copy(CONSTRUCTED_DIR / "10-constructed.yml", workdir)
    (workdir / "00-hosts.yml").write_text(
        "all:\n  hosts:\n    dev-app-01:\n      case_env: dev\n",
        encoding="utf-8",
    )
    parsed = _list_inventory(ansible_inventory, workdir)
    assert parsed["dev"]["hosts"] == ["dev-app-01"]
    assert not _membership_complete(parsed), "完整性断言必须能发现漏分组"


def test_processing_order_matters(ansible_inventory, tmp_path):
    """插件文件排在基础清单之前处理时，没有主机可推导，分组为空。"""
    workdir = tmp_path / "inv"
    workdir.mkdir()
    shutil.copy(CONSTRUCTED_DIR / "00-hosts.yml", workdir / "20-hosts.yml")
    shutil.copy(CONSTRUCTED_DIR / "10-constructed.yml", workdir / "05-constructed.yml")
    parsed = _list_inventory(ansible_inventory, workdir)
    assert "prod" not in parsed and "app" not in parsed
