"""失败分类：把平台任务的终态与输出解析成处置可用的结构化结果。

平台只给出任务状态与整段输出两个原始材料。处置（重试、隔离、
接管）需要的是结构化结论：整体成败、逐主机成败、失败类别。
本模块做这层解析：PLAY RECAP 逐主机计数是事实来源，任务状态
是平台口径，两者不一致时以逐主机计数为准修正整体结论。
"""
import re
from dataclasses import dataclass, field

TERMINAL_STATUSES = ("success", "error")
_RECAP_LINE = re.compile(
    r"^(?P<host>\S+)\s+:\s+ok=(?P<ok>\d+)\s+changed=(?P<changed>\d+)\s+"
    r"unreachable=(?P<unreachable>\d+)\s+failed=(?P<failed>\d+)"
    r"(?:\s+skipped=(?P<skipped>\d+))?(?:\s+rescued=(?P<rescued>\d+))?"
    r"(?:\s+ignored=(?P<ignored>\d+))?\s*$"
)

# 失败类别取值：
#   target_unreachable 目标不可达（连接层）
#   partial_failure     部分主机失败、部分成功
#   task_failed         任务整体失败且无成功主机
#   platform_error      平台层失败（拉取、组装、执行器调用）
#   timeout             等待超时，目标侧终态未知
#   not_found           任务不存在


@dataclass
class TaskOutcome:
    """一次执行的处置结论：状态、逐主机计数、失败类别与说明。"""

    task_id: object = None
    status: str = "unknown"  # success/partial/failed/timeout/not_found
    per_host: dict = field(default_factory=dict)
    failure_class: str = ""
    detail: str = ""

    @property
    def failed_hosts(self):
        return sorted(
            host
            for host, counts in self.per_host.items()
            if counts.get("failed", 0) > 0 or counts.get("unreachable", 0) > 0
        )

    @property
    def succeeded_hosts(self):
        return sorted(
            host
            for host, counts in self.per_host.items()
            if counts.get("failed", 0) == 0 and counts.get("unreachable", 0) == 0
        )


def parse_recap(output: str) -> dict:
    """解析 Ansible PLAY RECAP：返回 {主机: {ok, changed, unreachable, failed, ...}}。"""
    per_host = {}
    for line in (output or "").splitlines():
        match = _RECAP_LINE.match(line.strip())
        if not match:
            continue
        counts = {
            key: int(value)
            for key, value in match.groupdict().items()
            if key != "host" and value is not None
        }
        per_host[match.group("host")] = counts
    return per_host


def classify_task(task) -> TaskOutcome:
    """把平台任务对象（字典）分类为处置结论。

    平台状态 success 但逐主机计数里有 failed 时，按部分失败论：
    被 ignore 的失败任务会让退出码归零，平台口径与事实口径
    在这里分叉，处置以事实口径为准。
    """
    if task is None:
        return TaskOutcome(status="not_found", failure_class="not_found",
                           detail="平台无此任务")
    per_host = parse_recap(task.get("output") or "")
    failed = [
        host for host, c in per_host.items()
        if c.get("failed", 0) > 0 or c.get("unreachable", 0) > 0
    ]
    succeeded = [host for host in per_host if host not in failed]
    status = task.get("status")
    if status not in TERMINAL_STATUSES:
        return TaskOutcome(task_id=task.get("id"), status="running",
                           per_host=per_host, detail=f"平台状态 {status}，未到终态")
    if not per_host:
        # 无 recap 的终态任务：失败发生在 playbook 运行之前，属平台层。
        if status == "error":
            return TaskOutcome(task_id=task.get("id"), status="failed",
                               failure_class="platform_error",
                               detail="任务无 PLAY RECAP，失败在运行前阶段")
        return TaskOutcome(task_id=task.get("id"), status="success",
                           per_host=per_host, detail="任务成功且无逐主机计数")
    if failed and succeeded:
        unreachable_only = all(
            per_host[h].get("failed", 0) == 0 and per_host[h].get("unreachable", 0) > 0
            for h in failed
        )
        return TaskOutcome(
            task_id=task.get("id"), status="partial", per_host=per_host,
            failure_class="target_unreachable" if unreachable_only else "partial_failure",
            detail=f"失败主机 {sorted(failed)}，成功主机 {sorted(succeeded)}",
        )
    if failed:
        unreachable_only = all(
            per_host[h].get("failed", 0) == 0 and per_host[h].get("unreachable", 0) > 0
            for h in failed
        )
        return TaskOutcome(
            task_id=task.get("id"), status="failed", per_host=per_host,
            failure_class="target_unreachable" if unreachable_only else "task_failed",
            detail=f"全部目标失败：{sorted(failed)}",
        )
    return TaskOutcome(task_id=task.get("id"), status="success",
                       per_host=per_host, detail="全部主机成功")
