"""受控执行器：提议经登记校验与策略判定后才落到平台。

执行器是 agent 通道里唯一持有平台凭据的组件。模型与调用方只
提交提议（工具名、参数、环境、目标），执行器按固定顺序处置：
登记校验 -> 参数校验 -> 冻结检查 -> 策略判定 -> 按档执行。
失败按第 27 章的分类进入熔断与人工接管：连续失败达到阈值，
对应（工具，环境）范围熔断；部分失败与超时生成接管工单并
冻结该范围的变更类提议，只读提议在冻结期间照常放行。
"""
import time
from dataclasses import dataclass, field

from .failures import TaskOutcome, classify_task

RESULT_KINDS = ("executed", "pending", "refused")


@dataclass
class ProposalResult:
    """一次提议的处置结果。kind 三值：executed/pending/refused。"""

    kind: str
    outcome: TaskOutcome = None
    request_id: int = None
    refusal: str = ""
    decision_reasons: tuple = ()


@dataclass
class TakeoverTicket:
    """人工接管工单：冻结现场的完整快照，接管人据此处置。"""

    id: int
    tool_name: str
    environment: str
    outcome: TaskOutcome
    status: str = "open"  # open/resolved
    resolution: str = ""


class CircuitBreaker:
    """按（工具，环境）分键的熔断器：连续失败开断，冷却后半开试探。

    半开状态只放行一次试探执行，成功关断，失败立即重新开断。
    clock 可注入以便测试推进时间。
    """

    def __init__(self, threshold=3, cooldown_seconds=300, clock=time.time):
        self._threshold = threshold
        self._cooldown = cooldown_seconds
        self._clock = clock
        self._state = {}  # key -> {"failures": int, "opened_at": float|None, "probing": bool}

    def _entry(self, key):
        return self._state.setdefault(
            key, {"failures": 0, "opened_at": None, "probing": False}
        )

    def blocked(self, key) -> bool:
        """只读探查：当前是否拒绝执行（不消费半开试探名额）。"""
        entry = self._entry(key)
        if entry["opened_at"] is None:
            return False
        if entry["probing"]:
            return True
        return (self._clock() - entry["opened_at"]) < self._cooldown

    def allow(self, key) -> bool:
        """执行前的放行判定：半开时消费唯一一次试探名额。"""
        entry = self._entry(key)
        if entry["opened_at"] is None:
            return True
        if self._clock() - entry["opened_at"] >= self._cooldown:
            if not entry["probing"]:
                entry["probing"] = True
                return True
        return False

    def record_success(self, key):
        entry = self._entry(key)
        entry["failures"] = 0
        entry["opened_at"] = None
        entry["probing"] = False

    def record_failure(self, key):
        entry = self._entry(key)
        entry["probing"] = False
        entry["failures"] += 1
        if entry["failures"] >= self._threshold:
            entry["opened_at"] = self._clock()

    def is_open(self, key) -> bool:
        entry = self._entry(key)
        return entry["opened_at"] is not None


class ControlledExecutor:
    """受控执行器：串起登记、策略、审批、平台与失败处置。"""

    def __init__(self, access, registry, policy, approvals,
                 breaker=None, clock=time.time, sleep=time.sleep,
                 wait_timeout=600, poll_interval=5):
        self._access = access
        self._registry = registry
        self._policy = policy
        self._approvals = approvals
        self._breaker = breaker or CircuitBreaker(clock=clock)
        self._clock = clock
        self._sleep = sleep
        self._wait_timeout = wait_timeout
        self._poll_interval = poll_interval
        self._frozen = set()  # {(tool_name, environment)}
        self._tickets = {}
        self._next_ticket_id = 0
        self.audit = []

    # -- 审计与工单 -------------------------------------------------

    def _log(self, event, **fields):
        record = {"event": event, "at": self._clock()}
        record.update(fields)
        self.audit.append(record)

    def _open_ticket(self, tool_name, environment, outcome):
        self._next_ticket_id += 1
        ticket = TakeoverTicket(
            id=self._next_ticket_id,
            tool_name=tool_name,
            environment=environment,
            outcome=outcome,
        )
        self._tickets[ticket.id] = ticket
        self._frozen.add((tool_name, environment))
        self._log("takeover_opened", ticket_id=ticket.id,
                  tool=tool_name, environment=environment,
                  failure_class=outcome.failure_class)
        return ticket

    def open_tickets(self):
        return [t for t in self._tickets.values() if t.status == "open"]

    def resolve_takeover(self, ticket_id, action, by):
        """处置接管工单：resume 解冻并关单；keep_frozen 关单但保持冻结。

        回滚不在这里执行：回滚本身是一次变更提议，走 propose 的
        正常通道重新判定与审批（第 27 章 27.9 节）。
        """
        ticket = self._tickets.get(ticket_id)
        if ticket is None or ticket.status != "open":
            raise ValueError(f"接管工单不可处置：{ticket_id}")
        if action not in ("resume", "keep_frozen"):
            raise ValueError(f"未知处置动作：{action}")
        ticket.status = "resolved"
        ticket.resolution = f"{action} by {by}"
        if action == "resume":
            self._frozen.discard((ticket.tool_name, ticket.environment))
        self._log("takeover_resolved", ticket_id=ticket.id, action=action, by=by)
        return ticket

    def unfreeze(self, tool_name, environment, by):
        """人工直接解冻（keep_frozen 关单后，查清原因再单独解冻）。"""
        self._frozen.discard((tool_name, environment))
        self._log("scope_unfrozen", tool=tool_name, environment=environment, by=by)

    # -- 提议入口 ---------------------------------------------------

    def propose(self, tool_name, arguments, environment, targets, requester,
                wait_timeout=None):
        """处置一次提议：按档位返回 executed/pending/refused。"""
        spec = self._registry.get(tool_name)
        if spec is None:
            self._log("refused", tool=tool_name, reason="未登记工具")
            return ProposalResult("refused", refusal="未登记工具")
        problems = self._registry.validate_arguments(spec, arguments)
        if problems:
            self._log("refused", tool=tool_name, reason="参数校验失败",
                      problems=problems)
            return ProposalResult(
                "refused", refusal=f"参数校验失败：{'；'.join(problems)}"
            )
        decision = self._policy.decide(spec, environment,
                                       target_count=len(targets))
        if decision.tier == "deny":
            self._log("refused", tool=tool_name, reason="策略拒绝",
                      decision_reasons=decision.reasons)
            return ProposalResult("refused", refusal="策略拒绝",
                                  decision_reasons=decision.reasons)
        if spec.effect != "read" and (tool_name, environment) in self._frozen:
            self._log("refused", tool=tool_name, reason="范围已冻结")
            return ProposalResult("refused", refusal="该工具在此环境处于接管冻结中")
        if spec.effect != "read" and self._breaker.blocked(
            (tool_name, environment)
        ):
            self._log("refused", tool=tool_name, reason="熔断开启")
            return ProposalResult("refused", refusal="熔断开启，等待冷却或人工处置")
        if decision.tier == "approval":
            request = self._approvals.submit(
                tool_name, environment, arguments, targets, requester,
                approvers_required=decision.approvers_required,
            )
            self._log("pending", tool=tool_name, request_id=request.id,
                      decision_reasons=decision.reasons)
            return ProposalResult("pending", request_id=request.id,
                                  decision_reasons=decision.reasons)
        outcome = self._run_and_wait(spec, arguments, environment, wait_timeout)
        return ProposalResult("executed", outcome=outcome,
                              decision_reasons=decision.reasons)

    def execute_approved(self, request_id, grant_token, tool_name, arguments,
                         environment, targets, wait_timeout=None):
        """消费批准后执行：摘要与令牌由审批服务校验，通过后才落平台。"""
        spec = self._registry.get(tool_name)
        if spec is None:
            return ProposalResult("refused", refusal="未登记工具")
        self._approvals.consume(
            request_id, grant_token, tool_name, environment, arguments, targets
        )
        if (tool_name, environment) in self._frozen:
            self._log("refused", tool=tool_name, reason="范围已冻结")
            return ProposalResult("refused", refusal="该工具在此环境处于接管冻结中")
        if spec.effect != "read" and self._breaker.blocked(
            (tool_name, environment)
        ):
            self._log("refused", tool=tool_name, reason="熔断开启")
            return ProposalResult("refused", refusal="熔断开启，等待冷却或人工处置")
        outcome = self._run_and_wait(spec, arguments, environment, wait_timeout)
        return ProposalResult("executed", outcome=outcome)

    # -- 平台执行 ---------------------------------------------------

    def _run_and_wait(self, spec, arguments, environment, wait_timeout):
        timeout = self._wait_timeout if wait_timeout is None else wait_timeout
        key = (spec.name, environment)
        if spec.effect != "read":
            self._breaker.allow(key)  # 半开时在此消费试探名额
        templates = {t.get("name"): t for t in self._access.list_templates()}
        template = templates.get(spec.template)
        if template is None:
            outcome = TaskOutcome(status="failed", failure_class="platform_error",
                                  detail=f"平台无模板：{spec.template}")
            self._breaker.record_failure(key)
            self._log("executed", tool=spec.name, status=outcome.status,
                      failure_class=outcome.failure_class)
            return outcome
        task = self._access.run_template(
            template["id"],
            message=f"agent:{spec.name}",
            environment=arguments,
        )
        task_id = task.get("id")
        deadline = self._clock() + timeout
        while True:
            current = self._access.get_task(task_id)
            outcome = classify_task(current)
            if outcome.status != "running":
                break
            if self._clock() >= deadline:
                outcome = TaskOutcome(
                    task_id=task_id, status="timeout",
                    failure_class="timeout",
                    detail=f"等待 {timeout} 秒未到终态，目标侧终态未知，任务编号 {task_id}",
                )
                break
            self._sleep(self._poll_interval)
        # 熔断与接管只针对变更类执行：只读执行失败本身是信息，
        # 不冻结现场、不开接管工单，结论经审计与返回值上报。
        if spec.effect != "read":
            if outcome.status == "success":
                self._breaker.record_success(key)
            else:
                self._breaker.record_failure(key)
                if outcome.status in ("partial", "timeout"):
                    self._open_ticket(spec.name, environment, outcome)
        self._log("executed", tool=spec.name, task_id=task_id,
                  status=outcome.status, failure_class=outcome.failure_class)
        return outcome
