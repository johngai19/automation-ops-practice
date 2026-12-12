"""清单结构检查：三套环境与职能分组齐备，生产环境的审批门变量按设计分层。"""
import json

from conftest import ANSIBLE_DIR, run_cmd


def _inventory(ansible_inventory):
    result = run_cmd(
        [ansible_inventory, "-i", "inventories/case", "--list"],
        cwd=ANSIBLE_DIR,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(result.stdout)


def test_environment_groups_exist(ansible_inventory):
    inv = _inventory(ansible_inventory)
    for group in ("dev", "staging", "prod", "app", "middleware"):
        assert group in inv, f"清单缺少分组 {group}"


def test_prod_group_scale(ansible_inventory):
    inv = _inventory(ansible_inventory)
    assert sorted(inv["prod"]["hosts"]) == [
        "prod-app-01",
        "prod-app-02",
        "prod-mw-01",
        "prod-mw-02",
    ]


def test_approval_gate_layering(ansible_inventory):
    """生产环境 require_approval 为真，开发与预发为假，差异来自分组变量而非 playbook 分支。"""
    inv = _inventory(ansible_inventory)
    hostvars = inv["_meta"]["hostvars"]
    assert hostvars["prod-app-01"]["require_approval"] is True
    assert hostvars["prod-mw-01"]["require_approval"] is True
    assert hostvars["dev-app-01"]["require_approval"] is False
    assert hostvars["stg-app-01"]["require_approval"] is False


def test_env_name_layering(ansible_inventory):
    inv = _inventory(ansible_inventory)
    hostvars = inv["_meta"]["hostvars"]
    assert hostvars["dev-app-01"]["env_name"] == "dev"
    assert hostvars["stg-mw-01"]["env_name"] == "staging"
    assert hostvars["prod-app-02"]["env_name"] == "prod"
