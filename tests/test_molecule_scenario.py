"""Molecule 场景定义检查：文件齐备、驱动为非托管形态、步骤完整。

场景的实际执行（molecule test）是独立的实测动作，读数登记在
FACTS；本测试只保证场景定义本身不漂移。
"""
import yaml

from conftest import ANSIBLE_DIR

SCENARIO = ANSIBLE_DIR / "roles" / "baseline" / "molecule" / "default"


def test_scenario_files_exist():
    for name in ("molecule.yml", "converge.yml", "verify.yml", "destroy.yml"):
        assert (SCENARIO / name).exists(), f"场景缺少 {name}"


def test_scenario_uses_unmanaged_local_driver():
    with (SCENARIO / "molecule.yml").open(encoding="utf-8") as fh:
        config = yaml.safe_load(fh)
    assert config["driver"]["name"] == "default"
    assert config["driver"]["options"]["managed"] is False
    sequence = config["scenario"]["test_sequence"]
    assert sequence == ["destroy", "syntax", "converge", "idempotence", "verify", "destroy"]
    host_vars = config["provisioner"]["inventory"]["host_vars"]["localhost"]
    assert host_vars["ansible_connection"] == "local"
