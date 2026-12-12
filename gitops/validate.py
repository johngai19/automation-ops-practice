"""GitOps 清单的结构校验。

对 gitops/ 下的全部 YAML 与 JSON 做离线结构断言：文件可解析、对象类型
在允许集合内、Application 的项目与目的地与 AppProject 的登记一致、
镜像引用带不可变形态的标签或摘要、ApplicationSet 生成器引用的环境
参数齐备、Rollout 的金丝雀权重单调递增且分析模板引用存在、多集群
参数齐备且目的地在机群项目内登记。

校验只依赖清单本身，不连接集群。命令行运行退出码为零表示全部通过，
发现问题时逐条打印并以退出码 1 结束。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

GITOPS_ROOT = Path(__file__).resolve().parent

ALLOWED_KINDS = {
    ("argoproj.io/v1alpha1", "Application"),
    ("argoproj.io/v1alpha1", "ApplicationSet"),
    ("argoproj.io/v1alpha1", "AppProject"),
    ("argoproj.io/v1alpha1", "Rollout"),
    ("argoproj.io/v1alpha1", "AnalysisTemplate"),
    ("apps/v1", "Deployment"),
    ("v1", "Service"),
    ("kustomize.config.k8s.io/v1beta1", "Kustomization"),
}


def iter_documents(root: Path):
    """逐个产出 (路径, 文档) ；JSON 文件按单文档处理。"""
    for path in sorted(root.rglob("*")):
        if path.suffix == ".json":
            yield path, json.loads(path.read_text(encoding="utf-8"))
        elif path.suffix in {".yaml", ".yml"}:
            for doc in yaml.safe_load_all(path.read_text(encoding="utf-8")):
                if doc is not None:
                    yield path, doc


def load_documents(root: Path = GITOPS_ROOT) -> list[tuple[Path, dict]]:
    return [(p, d) for p, d in iter_documents(root) if isinstance(d, dict)]


def image_problems(documents) -> list[str]:
    """镜像引用必须带标签或摘要，且不得使用 latest。"""
    problems = []
    for path, doc in documents:
        if doc.get("kind") not in {"Deployment", "Rollout"}:
            continue
        containers = (
            doc.get("spec", {})
            .get("template", {})
            .get("spec", {})
            .get("containers", [])
        )
        for container in containers:
            image = container.get("image", "")
            ref = image.rsplit("/", 1)[-1]
            if "@sha256:" in image:
                continue
            if ":" not in ref:
                problems.append(f"{path.name}: 镜像 {image} 未带标签或摘要")
            elif ref.rsplit(":", 1)[-1] == "latest":
                problems.append(f"{path.name}: 镜像 {image} 使用浮动标签 latest")
    return problems


def application_problems(documents) -> list[str]:
    """Application 的项目、源与目的地必须与 AppProject 登记对齐。"""
    problems = []
    projects = {
        doc["metadata"]["name"]: doc
        for _, doc in documents
        if doc.get("kind") == "AppProject"
    }
    for path, doc in documents:
        if doc.get("kind") != "Application":
            continue
        spec = doc.get("spec", {})
        project = projects.get(spec.get("project"))
        if project is None:
            problems.append(f"{path.name}: 引用的项目 {spec.get('project')} 未登记")
            continue
        pspec = project.get("spec", {})
        source = spec.get("source", {})
        if source.get("repoURL") not in pspec.get("sourceRepos", []):
            problems.append(f"{path.name}: 源仓库不在项目 {project['metadata']['name']} 的允许集合内")
        dest = spec.get("destination", {})
        allowed = {
            (d.get("server"), d.get("namespace"))
            for d in pspec.get("destinations", [])
        }
        if (dest.get("server"), dest.get("namespace")) not in allowed:
            problems.append(f"{path.name}: 目的地 {dest.get('namespace')} 不在项目允许集合内")
        whitelist = {
            (e.get("group"), e.get("kind"))
            for e in pspec.get("namespaceResourceWhitelist", [])
        }
        for group, kind in [("apps", "Deployment"), ("", "Service")]:
            if (group, kind) not in whitelist:
                problems.append(f"{path.name}: 项目未放行 {kind}")
    return problems


def appset_problems(root: Path, documents) -> list[str]:
    """Git 生成器引用的 config.json 必须给出模板用到的全部参数。"""
    problems = []
    required = {"environment", "cluster", "namespace", "targetRevision", "prune", "selfHeal"}
    for path in sorted((root / "overlays").glob("*/config.json")):
        config = json.loads(path.read_text(encoding="utf-8"))
        missing = required - set(config)
        if missing:
            problems.append(f"{path}: 缺少生成器参数 {sorted(missing)}")
    for _, doc in documents:
        if doc.get("kind") != "ApplicationSet":
            continue
        for generator in doc.get("spec", {}).get("generators", []):
            if "list" in generator:
                for element in generator["list"].get("elements", []):
                    for key in ("service", "namespace", "path"):
                        if key not in element:
                            problems.append(f"列表生成器元素缺少 {key}: {element}")
    return problems


def rollout_problems(documents) -> list[str]:
    """金丝雀权重单调递增且不超 100；分析模板引用必须在仓内存在。"""
    problems = []
    templates = {
        doc["metadata"]["name"]
        for _, doc in documents
        if doc.get("kind") == "AnalysisTemplate"
    }
    for path, doc in documents:
        if doc.get("kind") != "Rollout":
            continue
        strategy = doc.get("spec", {}).get("strategy", {})
        canary = strategy.get("canary", {})
        weights = [
            step["setWeight"]
            for step in canary.get("steps", [])
            if "setWeight" in step
        ]
        if weights != sorted(weights) or (weights and weights[-1] > 100):
            problems.append(f"{path.name}: 金丝雀权重序列不单调或超限 {weights}")
        refs = []
        for step in canary.get("steps", []):
            analysis = step.get("analysis")
            if analysis:
                refs += [t["templateName"] for t in analysis.get("templates", [])]
        blue_green = strategy.get("blueGreen", {})
        for phase in ("prePromotionAnalysis", "postPromotionAnalysis"):
            phase_spec = blue_green.get(phase)
            if phase_spec:
                refs += [t["templateName"] for t in phase_spec.get("templates", [])]
        for ref in refs:
            if ref not in templates:
                problems.append(f"{path.name}: 引用的分析模板 {ref} 不在仓内")
    return problems


def multicluster_problems(root: Path, documents) -> list[str]:
    """多集群分发的参数与登记对齐（第 19 章）。

    集群参数文件必须给出模板用到的全部参数，clusterName 与目录名一致，
    集群地址互不重复；每台集群要有对应的覆写目录；机群应用集模板引用
    的项目必须已登记，且每台集群的目的地在该项目内有登记。
    """
    problems = []
    required = {
        "clusterName", "server", "region", "tier", "namespace",
        "targetRevision", "prune", "selfHeal", "registry",
    }
    clusters = {}
    clusters_dir = root / "multicluster" / "clusters"
    if clusters_dir.is_dir():
        for path in sorted(clusters_dir.glob("*/cluster.json")):
            config = json.loads(path.read_text(encoding="utf-8"))
            missing = required - set(config)
            if missing:
                problems.append(f"{path}: 缺少集群参数 {sorted(missing)}")
            name = config.get("clusterName")
            if name != path.parent.name:
                problems.append(f"{path}: clusterName {name} 与目录名 {path.parent.name} 不一致")
            overlay = root / "multicluster" / "overlays" / str(name) / "kustomization.yaml"
            if not overlay.is_file():
                problems.append(f"{path}: 集群 {name} 缺少覆写目录 {overlay}")
            clusters[str(name)] = config
    servers = [c.get("server") for c in clusters.values()]
    if len(servers) != len(set(servers)):
        problems.append("集群参数中存在重复的 server 地址")
    projects = {
        doc["metadata"]["name"]: doc
        for _, doc in documents
        if doc.get("kind") == "AppProject"
    }
    for _, doc in documents:
        if doc.get("kind") != "ApplicationSet":
            continue
        generators = doc.get("spec", {}).get("generators", [])
        uses_clusters = any(
            "git" in g
            and any(
                "multicluster/clusters" in f.get("path", "")
                for f in g["git"].get("files", [])
            )
            for g in generators
        )
        if not uses_clusters:
            continue
        template_spec = doc.get("spec", {}).get("template", {}).get("spec", {})
        project = projects.get(template_spec.get("project"))
        if project is None:
            problems.append(
                f"{doc['metadata']['name']}: 模板引用的项目 {template_spec.get('project')} 未登记"
            )
            continue
        allowed = {
            (d.get("server"), d.get("namespace"))
            for d in project.get("spec", {}).get("destinations", [])
        }
        for name, config in clusters.items():
            if (config.get("server"), config.get("namespace")) not in allowed:
                problems.append(
                    f"集群 {name} 的目的地未在项目 {project['metadata']['name']} 内登记"
                )
    return problems


def validate(root: Path = GITOPS_ROOT) -> list[str]:
    documents = load_documents(root)
    problems = []
    for path, doc in documents:
        key = (doc.get("apiVersion"), doc.get("kind"))
        if "apiVersion" in doc and key not in ALLOWED_KINDS:
            problems.append(f"{path.name}: 对象类型不在允许集合内 {key}")
    problems += image_problems(documents)
    problems += application_problems(documents)
    problems += appset_problems(root, documents)
    problems += rollout_problems(documents)
    problems += multicluster_problems(root, documents)
    return problems


def main() -> int:
    problems = validate()
    for problem in problems:
        print(problem)
    if problems:
        print(f"共 {len(problems)} 项问题")
        return 1
    print("gitops 清单校验通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
