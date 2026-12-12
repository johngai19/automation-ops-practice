"""声明式导入器：把 definitions 中的期望状态收敛到 Semaphore 实例。

对齐规则是按名匹配。对象不存在则创建；模板与环境的受管字段与定义
不一致则更新；其余对象保持不动。导入器对同一定义重复执行时，
第二次起不产生任何创建与更新动作，这一性质由测试直接断言。
"""
import json
from dataclasses import dataclass, field

import yaml

from .client import SemaphoreClient


@dataclass
class ImportReport:
    """一次导入的动作清单，按对象类别统计创建、更新与未变更数。"""

    created: list = field(default_factory=list)
    updated: list = field(default_factory=list)
    unchanged: list = field(default_factory=list)

    def record(self, action: str, label: str):
        getattr(self, action).append(label)

    @property
    def changed(self) -> int:
        return len(self.created) + len(self.updated)


def load_definitions(path) -> dict:
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _by_name(items, name):
    for item in items:
        if item.get("name") == name:
            return item
    return None


class Importer:
    def __init__(self, client: SemaphoreClient):
        self.client = client

    def apply(self, definitions: dict) -> ImportReport:
        report = ImportReport()
        project = self._ensure_project(definitions["project"], report)
        project_id = project["id"]
        none_key_id = self._none_key_id(project_id)
        repository = self._ensure_repository(
            project_id, definitions["repository"], none_key_id, report
        )
        inventories = {
            spec["name"]: self._ensure_inventory(project_id, spec, none_key_id, report)
            for spec in definitions.get("inventories", [])
        }
        environments = {
            spec["name"]: self._ensure_environment(project_id, spec, report)
            for spec in definitions.get("environments", [])
        }
        for spec in definitions.get("templates", []):
            self._ensure_template(
                project_id, spec, repository, inventories, environments, report
            )
        return report

    # 项目 ----------------------------------------------------------------
    def _ensure_project(self, spec, report):
        existing = _by_name(self.client.list_projects(), spec["name"])
        if existing:
            report.record("unchanged", f"project:{spec['name']}")
            return existing
        payload = {
            "name": spec["name"],
            "alert": bool(spec.get("alert", False)),
            "max_parallel_tasks": int(spec.get("max_parallel_tasks", 0)),
        }
        created = self.client.create_project(payload)
        report.record("created", f"project:{spec['name']}")
        return created

    # 访问密钥 --------------------------------------------------------------
    def _none_key_id(self, project_id):
        """项目内置的 None 密钥编号。仓库与清单创建时必须引用它：
        ssh_key_id 为空时 Semaphore 2.20 的接口返回 404，不给出校验提示。"""
        for key in self.client.list_keys(project_id):
            if key.get("type") == "none":
                return key["id"]
        raise ValueError(f"项目 {project_id} 缺少内置的 None 密钥")

    # 仓库 ----------------------------------------------------------------
    def _ensure_repository(self, project_id, spec, none_key_id, report):
        existing = _by_name(self.client.list_repositories(project_id), spec["name"])
        if existing:
            report.record("unchanged", f"repository:{spec['name']}")
            return existing
        payload = {
            "project_id": project_id,
            "name": spec["name"],
            "git_url": spec["git_url"],
            "git_branch": spec.get("git_branch", "main"),
            "ssh_key_id": none_key_id,
        }
        created = self.client.create_repository(project_id, payload)
        report.record("created", f"repository:{spec['name']}")
        return created

    # 清单 ----------------------------------------------------------------
    def _ensure_inventory(self, project_id, spec, none_key_id, report):
        existing = _by_name(self.client.list_inventory(project_id), spec["name"])
        if existing:
            report.record("unchanged", f"inventory:{spec['name']}")
            return existing
        payload = {
            "project_id": project_id,
            "name": spec["name"],
            "type": spec.get("type", "static"),
            "inventory": spec.get("inventory", ""),
            "ssh_key_id": none_key_id,
            "become_key_id": None,
        }
        created = self.client.create_inventory(project_id, payload)
        report.record("created", f"inventory:{spec['name']}")
        return created

    # 环境 ----------------------------------------------------------------
    @staticmethod
    def _environment_payload(project_id, spec):
        return {
            "project_id": project_id,
            "name": spec["name"],
            "json": json.dumps(spec.get("json", {}), ensure_ascii=False, sort_keys=True),
            "env": json.dumps(spec.get("env", {}), ensure_ascii=False, sort_keys=True),
        }

    def _ensure_environment(self, project_id, spec, report):
        existing = _by_name(self.client.list_environments(project_id), spec["name"])
        payload = self._environment_payload(project_id, spec)
        if existing is None:
            created = self.client.create_environment(project_id, payload)
            report.record("created", f"environment:{spec['name']}")
            return created
        if existing.get("json") != payload["json"] or existing.get("env") != payload["env"]:
            payload["id"] = existing["id"]
            self.client.update_environment(project_id, existing["id"], payload)
            report.record("updated", f"environment:{spec['name']}")
            return existing
        report.record("unchanged", f"environment:{spec['name']}")
        return existing

    # 模板 ----------------------------------------------------------------
    @staticmethod
    def _template_payload(project_id, spec, repository, inventories, environments):
        return {
            "project_id": project_id,
            "name": spec["name"],
            "playbook": spec["playbook"],
            "inventory_id": inventories[spec["inventory"]]["id"],
            "repository_id": repository["id"],
            "environment_id": environments[spec["environment"]]["id"],
            "description": spec.get("description", ""),
            # Semaphore 2.20 要求 arguments 为合法 JSON 字符串，空串返回 400
            "arguments": spec.get("arguments", "[]"),
            # 2.20 的应用类型字段名为 app；缺失时任务执行报 exec: no command
            "app": spec.get("app", "ansible"),
            "allow_override_args": True,
            "suppress_success_alerts": True,
            "autorun": False,
        }

    # 受管字段：导入器只对这些字段负责，平台侧的其他设置不被覆盖。
    _TEMPLATE_MANAGED = (
        "playbook",
        "inventory_id",
        "repository_id",
        "environment_id",
        "description",
        "arguments",
        "app",
    )

    def _ensure_template(self, project_id, spec, repository, inventories, environments, report):
        existing = _by_name(self.client.list_templates(project_id), spec["name"])
        payload = self._template_payload(project_id, spec, repository, inventories, environments)
        if existing is None:
            created = self.client.create_template(project_id, payload)
            report.record("created", f"template:{spec['name']}")
            return created
        drift = [
            key for key in self._TEMPLATE_MANAGED if existing.get(key) != payload.get(key)
        ]
        if drift:
            payload["id"] = existing["id"]
            self.client.update_template(project_id, existing["id"], payload)
            report.record("updated", f"template:{spec['name']}")
            return existing
        report.record("unchanged", f"template:{spec['name']}")
        return existing
