"""多集群分发的结构断言（第 19 章）。

把本章的口径写成仓内可执行的断言：集群参数齐备且与目录一致、
集群地址唯一、目的地在机群项目内登记、机群应用集的生成与模板
接线正确、集群层只登记差异、单集群项目的存量边界不被分发改动。
断言只读 gitops/ 下的定义文件，不连接集群；清单级校验函数出自
gitops/validate.py。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
GITOPS = ROOT / "gitops"
MULTICLUSTER = GITOPS / "multicluster"


def _load_validate():
    spec = importlib.util.spec_from_file_location(
        "gitops_validate", GITOPS / "validate.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


validate = _load_validate()
DOCUMENTS = validate.load_documents(GITOPS)
CLUSTERS = {
    path.parent.name: json.loads(path.read_text(encoding="utf-8"))
    for path in sorted((MULTICLUSTER / "clusters").glob("*/cluster.json"))
}


def _doc(kind: str, name: str) -> dict:
    for _, doc in DOCUMENTS:
        if doc.get("kind") == kind and doc["metadata"]["name"] == name:
            return doc
    raise AssertionError(f"未找到 {kind} {name}")


def _yaml(path: Path):
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def test_multicluster_problems_empty():
    assert validate.multicluster_problems(GITOPS, DOCUMENTS) == []


def test_cluster_parameters_complete_and_named_by_directory():
    assert set(CLUSTERS) == {"east", "west"}
    required = {
        "clusterName", "server", "region", "tier", "namespace",
        "targetRevision", "prune", "selfHeal", "registry",
    }
    for dirname, config in CLUSTERS.items():
        assert required <= set(config)
        assert config["clusterName"] == dirname
        assert config["namespace"] == "caseapp-prod"
        assert config["prune"] == "false"
        assert config["selfHeal"] == "true"


def test_cluster_servers_unique():
    servers = [config["server"] for config in CLUSTERS.values()]
    assert len(servers) == len(set(servers))


def test_fleet_project_registers_cluster_destinations():
    project = _doc("AppProject", "case-fleet")
    destinations = {
        (d["server"], d["namespace"]) for d in project["spec"]["destinations"]
    }
    expected = {
        (config["server"], config["namespace"]) for config in CLUSTERS.values()
    }
    assert destinations == expected
    whitelist = {
        (e["group"], e["kind"])
        for e in project["spec"]["namespaceResourceWhitelist"]
    }
    case = _doc("AppProject", "case")
    case_whitelist = {
        (e["group"], e["kind"]) for e in case["spec"]["namespaceResourceWhitelist"]
    }
    assert whitelist == case_whitelist


def test_case_project_single_cluster_boundary_unchanged():
    case = _doc("AppProject", "case")
    servers = {d["server"] for d in case["spec"]["destinations"]}
    assert servers == {"https://kubernetes.default.svc"}


def test_fleet_appset_generator_and_template():
    appset = _doc("ApplicationSet", "caseapp-fleet")
    generator = appset["spec"]["generators"][0]["git"]
    assert generator["files"] == [
        {"path": "gitops/multicluster/clusters/*/cluster.json"}
    ]
    template = appset["spec"]["template"]
    assert template["metadata"]["name"] == "caseapp-fleet-{{clusterName}}"
    spec = template["spec"]
    assert spec["project"] == "case-fleet"
    assert spec["source"]["path"] == "gitops/multicluster/overlays/{{clusterName}}"
    assert spec["destination"]["server"] == "{{server}}"
    automated = spec["syncPolicy"]["automated"]
    assert automated == {"prune": "{{prune}}", "selfHeal": "{{selfHeal}}"}


def test_cluster_overlays_layer_on_prod():
    for name in CLUSTERS:
        doc = _yaml(MULTICLUSTER / f"overlays/{name}/kustomization.yaml")
        assert "../../../overlays/prod" in doc["resources"]


def test_cluster_registry_matches_parameters():
    for name, config in CLUSTERS.items():
        doc = _yaml(MULTICLUSTER / f"overlays/{name}/kustomization.yaml")
        images = {entry["name"]: entry["newName"] for entry in doc["images"]}
        assert images == {
            "registry.example.com/caseapp": f"{config['registry']}/caseapp"
        }


def test_cluster_overlay_differences_are_explicit():
    east = _yaml(MULTICLUSTER / "overlays/east/kustomization.yaml")
    assert "replicas" not in east
    assert "patches" not in east
    west = _yaml(MULTICLUSTER / "overlays/west/kustomization.yaml")
    assert west["replicas"] == [{"name": "caseapp", "count": 2}]
    patch_ops = west["patches"][0]["patch"]
    assert "150m" in patch_ops and "192Mi" in patch_ops
