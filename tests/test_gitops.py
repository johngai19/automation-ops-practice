"""GitOps 声明的结构断言（第 16 至 18 章）。

把三章的口径写成仓内可执行的断言：项目边界与应用目的地对齐、
镜像引用形态、同步策略按环境分档、应用集生成参数齐备、金丝雀
步骤与分析模板引用的完整性。断言只读 gitops/ 下的定义文件，
不连接集群；清单级校验函数出自 gitops/validate.py。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
GITOPS = ROOT / "gitops"


def _load_validate():
    spec = importlib.util.spec_from_file_location(
        "gitops_validate", GITOPS / "validate.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


validate = _load_validate()
DOCUMENTS = validate.load_documents(GITOPS)


def _docs(kind: str) -> list[dict]:
    return [doc for _, doc in DOCUMENTS if doc.get("kind") == kind]


def _doc(kind: str, name: str) -> dict:
    for doc in _docs(kind):
        if doc["metadata"]["name"] == name:
            return doc
    raise AssertionError(f"未找到 {kind} {name}")


def _yaml(path: Path):
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def test_validate_reports_no_problems():
    assert validate.validate(GITOPS) == []


def test_all_kinds_in_allowed_set():
    for _, doc in DOCUMENTS:
        if "apiVersion" in doc:
            assert (doc["apiVersion"], doc["kind"]) in validate.ALLOWED_KINDS


def test_projects_register_both_boundaries():
    names = {doc["metadata"]["name"] for doc in _docs("AppProject")}
    # case-fleet 由第七批（第 19 章）加入：机群目的地与单集群项目分开登记。
    assert names == {"case", "platform", "case-fleet"}
    case = _doc("AppProject", "case")
    namespaces = {d["namespace"] for d in case["spec"]["destinations"]}
    assert namespaces == {"caseapp-dev", "caseapp-staging", "caseapp-prod"}


def test_applications_cover_three_environments():
    apps = {doc["metadata"]["name"]: doc for doc in _docs("Application")}
    assert set(apps) == {"caseapp-dev", "caseapp-staging", "caseapp-prod"}
    for name, doc in apps.items():
        env = name.rsplit("-", 1)[-1]
        assert doc["spec"]["project"] == "case"
        assert doc["spec"]["destination"]["namespace"] == f"caseapp-{env}"
        assert doc["spec"]["source"]["path"] == f"gitops/overlays/{env}"


def test_sync_policy_graded_by_environment():
    staging = _doc("Application", "caseapp-staging")
    assert staging["spec"]["syncPolicy"]["automated"]["prune"] is True
    for name in ("caseapp-dev", "caseapp-prod"):
        doc = _doc("Application", name)
        automated = doc["spec"]["syncPolicy"]["automated"]
        assert automated["prune"] is False
        assert automated["selfHeal"] is True
        assert "ServerSideApply=true" in doc["spec"]["syncPolicy"]["syncOptions"]


def test_images_pinned_by_tag_not_latest():
    assert validate.image_problems(DOCUMENTS) == []
    deployment = _yaml(GITOPS / "base/caseapp/deployment.yaml")
    image = deployment["spec"]["template"]["spec"]["containers"][0]["image"]
    assert image == "registry.example.com/caseapp:1.4.2"


def test_kustomize_overlays_reference_base():
    for env, replicas in (("dev", 1), ("staging", 2), ("prod", 4)):
        doc = _yaml(GITOPS / f"overlays/{env}/kustomization.yaml")
        assert "../../base/caseapp" in doc["resources"]
        assert doc["namespace"] == f"caseapp-{env}"
        assert doc["replicas"] == [{"name": "caseapp", "count": replicas}]


def test_appset_git_generator_parameters_complete():
    configs = {}
    for env in ("dev", "staging", "prod"):
        config = json.loads(
            (GITOPS / f"overlays/{env}/config.json").read_text(encoding="utf-8")
        )
        configs[env] = config
        assert config["namespace"] == f"caseapp-{env}"
    assert configs["staging"]["prune"] == "true"
    assert configs["prod"]["prune"] == "false"
    appset = _doc("ApplicationSet", "caseapp-environments")
    generator = appset["spec"]["generators"][0]["git"]
    assert generator["files"] == [{"path": "gitops/overlays/*/config.json"}]
    template = appset["spec"]["template"]
    assert template["metadata"]["name"] == "caseapp-{{environment}}"
    assert template["spec"]["syncPolicy"]["automated"]["prune"] == "{{prune}}"


def test_appset_list_generator_elements_complete():
    appset = _doc("ApplicationSet", "platform-services")
    elements = appset["spec"]["generators"][0]["list"]["elements"]
    assert {e["service"] for e in elements} == {"ingress-controller", "cert-manager"}
    assert appset["spec"]["template"]["spec"]["project"] == "platform"


def test_canary_steps_and_analysis_wiring():
    rollout = _doc("Rollout", "caseapp")
    canary = rollout["spec"]["strategy"]["canary"]
    assert canary["canaryService"] == "caseapp-canary"
    assert canary["stableService"] == "caseapp"
    weights = [s["setWeight"] for s in canary["steps"] if "setWeight" in s]
    assert weights == [10, 30, 60, 100]
    analysis_steps = [s["analysis"] for s in canary["steps"] if "analysis" in s]
    assert len(analysis_steps) == 1
    names = {t["templateName"] for t in analysis_steps[0]["templates"]}
    assert names == {"success-rate", "smoke-check"}


def test_bluegreen_manual_promotion_and_delay():
    rollout = _doc("Rollout", "caseapp-bg")
    blue_green = rollout["spec"]["strategy"]["blueGreen"]
    assert blue_green["autoPromotionEnabled"] is False
    assert blue_green["activeService"] == "caseapp"
    assert blue_green["previewService"] == "caseapp-preview"
    assert blue_green["scaleDownDelaySeconds"] == 1800
    assert "prePromotionAnalysis" in blue_green
    assert "postPromotionAnalysis" in blue_green


def test_analysis_templates_present_with_conditions():
    templates = {doc["metadata"]["name"]: doc for doc in _docs("AnalysisTemplate")}
    assert set(templates) == {"success-rate", "smoke-check"}
    metric = templates["success-rate"]["spec"]["metrics"][0]
    assert metric["successCondition"] == "result[0] >= 0.99"
    assert metric["failureLimit"] == 3
    assert "prometheus" in metric["provider"]
    smoke = templates["smoke-check"]["spec"]["metrics"][0]
    assert smoke["failureLimit"] == 0
    assert "job" in smoke["provider"]


def test_rollout_selector_matches_services():
    rollout = _doc("Rollout", "caseapp")
    labels = rollout["spec"]["selector"]["matchLabels"]
    services = {doc["metadata"]["name"]: doc for doc in _docs("Service")}
    assert services["caseapp-canary"]["spec"]["selector"] == labels
    assert services["caseapp-preview"]["spec"]["selector"] == labels
