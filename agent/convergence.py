"""权限收敛分析：从审计记录统计每件工具的实际使用面，给出收敛建议。

收敛的方向只有一个：权限面随实际使用收窄。分析只产出建议，不改
登记表与策略定义本身——每条建议都带证据计数，执行走评审：下架与
降档经评审改登记或策略，升档与冻结同样经评审。扩权不走本模块：
新工具与新作用面按第 25 章的登记流程单独立项。
"""
from dataclasses import dataclass, field

ACTIONS = ("review_removal", "review_tier", "review_downgrade", "review_escalate")


@dataclass
class ToolUsage:
    """一件工具在一个统计周期内的使用面计数。"""

    tool: str
    effect: str = ""
    proposals: int = 0
    executed: int = 0
    succeeded: int = 0
    failed: int = 0
    pending: int = 0
    refused: int = 0
    takeovers: int = 0

    @property
    def failure_rate(self):
        return self.failed / self.executed if self.executed else 0.0


@dataclass
class Suggestion:
    """一条收敛建议：动作、对象与支撑这条建议的证据计数。"""

    tool: str
    action: str
    evidence: dict = field(default_factory=dict)
    reason: str = ""


def usage_report(audit, registry):
    """把执行器审计事件聚合为逐工具的使用面。

    审计事件的口径与 executor 的 _log 一致：executed 带 status 与
    failure_class，pending 与 refused 按结果种类计数，takeover_opened
    记接管次数。未登记工具的拒绝事件没有工具登记可依，单独归入
    以事件原文命名的条目，不并入任何已登记工具。
    """
    usage = {name: ToolUsage(tool=name, effect=registry.get(name).effect)
             for name in registry.names()}
    for record in audit:
        event = record.get("event")
        tool = record.get("tool", "")
        if event == "takeover_opened":
            if tool in usage:
                usage[tool].takeovers += 1
            continue
        if event not in ("executed", "pending", "refused"):
            continue
        entry = usage.setdefault(tool, ToolUsage(tool=tool))
        entry.proposals += 1
        if event == "executed":
            entry.executed += 1
            if record.get("status") == "success":
                entry.succeeded += 1
            else:
                entry.failed += 1
        elif event == "pending":
            entry.pending += 1
        else:
            entry.refused += 1
    return usage


def suggest_convergence(usage, min_executions=10, failure_threshold=0.3):
    """按使用面给出收敛建议，规则四条，命中即登记，互不排斥。

    - 周期内零提议的已登记工具：权限面闲置，建议评审下架。
    - 有提议但从未执行（全数停在审批或被拒绝）：作用面与档位
      至少一处与实际需求脱节，建议评审档位与登记范围。
    - 变更类工具执行样本达到门槛且零失败、零接管：处置记录
      干净，建议评审是否降档——降档只走评审，建议本身不生效。
    - 执行失败率超过阈值或接管次数不为零：风险信号，建议评审
      升档或缩小作用面。
    """
    suggestions = []
    for tool in sorted(usage):
        entry = usage[tool]
        evidence = {
            "proposals": entry.proposals,
            "executed": entry.executed,
            "succeeded": entry.succeeded,
            "failed": entry.failed,
            "pending": entry.pending,
            "refused": entry.refused,
            "takeovers": entry.takeovers,
        }
        if entry.effect and entry.proposals == 0:
            suggestions.append(Suggestion(
                tool=tool, action="review_removal", evidence=evidence,
                reason="统计周期内零提议，登记权限闲置",
            ))
            continue
        if entry.proposals > 0 and entry.executed == 0:
            suggestions.append(Suggestion(
                tool=tool, action="review_tier", evidence=evidence,
                reason="有提议但从未执行，档位或作用面与需求脱节待核",
            ))
        if (
            entry.effect == "change"
            and entry.executed >= min_executions
            and entry.failed == 0
            and entry.takeovers == 0
        ):
            suggestions.append(Suggestion(
                tool=tool, action="review_downgrade", evidence=evidence,
                reason="变更类执行记录干净且样本量达门槛，可评审降档",
            ))
        if entry.executed and (
            entry.failure_rate > failure_threshold or entry.takeovers > 0
        ):
            suggestions.append(Suggestion(
                tool=tool, action="review_escalate", evidence=evidence,
                reason="失败率超阈值或发生过接管，可评审升档或收窄作用面",
            ))
    return suggestions
