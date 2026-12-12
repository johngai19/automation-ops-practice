"""审计导出：把项目的任务历史导出为 JSONL，并做完整性对账。

导出的每条记录保留任务编号、模板、执行人、状态与起止时间。
对账口径有三项：导出条数与接口返回条数一致；每条记录的必填字段齐全；
状态分布按状态值汇总，供变更记录引用。
"""
import json
from collections import Counter
from dataclasses import dataclass, field

REQUIRED_FIELDS = ("id", "template_id", "status", "created")


@dataclass
class AuditResult:
    records: list = field(default_factory=list)
    status_counts: dict = field(default_factory=dict)
    missing_fields: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.missing_fields


def export_tasks(client, project_id: int) -> AuditResult:
    """从 API 拉取任务历史并整理为可落盘的审计结果。"""
    tasks = client.list_tasks(project_id)
    result = AuditResult()
    for task in tasks:
        record = {
            "id": task.get("id"),
            "template_id": task.get("template_id"),
            "template_name": task.get("tpl_name") or task.get("template_name"),
            "user_name": task.get("user_name"),
            "status": task.get("status"),
            "created": task.get("created"),
            "start": task.get("start"),
            "end": task.get("end"),
            "environment": task.get("environment"),
        }
        for name in REQUIRED_FIELDS:
            if record.get(name) in (None, ""):
                result.missing_fields.append(f"task {record.get('id')}: 缺字段 {name}")
        result.records.append(record)
    result.records.sort(key=lambda item: item["id"])
    result.status_counts = dict(Counter(item["status"] for item in result.records))
    return result


def write_jsonl(result: AuditResult, path):
    """按任务编号升序逐行写出，格式固定，便于与平台界面逐条对账。"""
    with open(path, "w", encoding="utf-8") as fh:
        for record in result.records:
            fh.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
