"""变量分层检查：环境、职能、单机三层变量的解析结果符合第 6 章的顺序。

顺序以 ansible-inventory 的实际解析为准：分组优先级显式声明
（环境组 20 高于职能组 10），单机变量高于一切分组变量。
"""
import json

from conftest import ANSIBLE_DIR, run_cmd


def _hostvars(ansible_inventory):
    result = run_cmd(
        [ansible_inventory, "-i", "inventories/case", "--list"],
        cwd=ANSIBLE_DIR,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(result.stdout)["_meta"]["hostvars"]


def test_env_layer_beats_function_layer(ansible_inventory):
    """同名变量在环境组与职能组都有定义时，取环境组的值。"""
    hostvars = _hostvars(ansible_inventory)
    # app 组给出 14，dev 组给出 7，环境组胜出
    assert hostvars["dev-app-01"]["log_retention_days"] == 7
    # middleware 组给出 21，staging 组给出 14，环境组胜出
    assert hostvars["stg-mw-01"]["log_retention_days"] == 14
    # app 组给出 14，prod 组给出 30，环境组胜出
    assert hostvars["prod-app-02"]["log_retention_days"] == 30
    assert hostvars["prod-mw-01"]["log_retention_days"] == 30


def test_function_layer_supplies_its_own_vars(ansible_inventory):
    """环境组未定义的变量由职能组给出，两个职能取值不同。"""
    hostvars = _hostvars(ansible_inventory)
    assert hostvars["dev-app-01"]["service_tier"] == "app"
    assert hostvars["dev-mw-01"]["service_tier"] == "middleware"
    assert hostvars["prod-mw-02"]["service_tier"] == "middleware"


def test_host_vars_beat_all_groups(ansible_inventory):
    """单机变量覆盖分组变量，只影响该主机本身。"""
    hostvars = _hostvars(ansible_inventory)
    assert hostvars["prod-app-01"]["log_retention_days"] == 45
    # 同组其他主机不受单机变量影响
    assert hostvars["prod-app-02"]["log_retention_days"] == 30
