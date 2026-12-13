"""策略引擎：把一次工具提议判定到三档护栏之一。

引擎只读策略定义与工具登记，不做执行。判定结果带理由列表，
逐条写明命中的规则，审计与接管时据此复盘判定是否正确。
判定顺序即 policy.yaml 头注的五步，顺序不可交换：
拒绝类规则永远先于放行类规则求值。
"""
from dataclasses import dataclass, field
from pathlib import Path

import yaml

TIERS = ("auto", "approval", "deny")
_TIER_RANK = {"auto": 0, "approval": 1, "deny": 2}


class PolicyError(RuntimeError):
    """策略定义结构错误，进程启动时抛出。"""


@dataclass(frozen=True)
class Decision:
    """一次判定：档位、所需批准人数与命中规则的理由列表。"""

    tier: str
    approvers_required: int = 0
    reasons: tuple = field(default_factory=tuple)


class PolicyEngine:
    """按策略定义求值：decide 是唯一的判定入口。"""

    def __init__(self, definition: dict):
        self._definition = definition
        self._validate(definition)

    @classmethod
    def load(cls, path):
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise PolicyError("策略定义顶层必须是映射")
        return cls(data)

    @staticmethod
    def _validate(definition):
        defaults = definition.get("defaults") or {}
        for effect, tier in defaults.items():
            if tier not in TIERS:
                raise PolicyError(f"默认档非法：{effect} -> {tier!r}")
        for override in definition.get("overrides") or []:
            tier = override.get("tier")
            if tier not in TIERS:
                raise PolicyError(f"覆写档位非法：{override!r}")
            # 覆写把变更类从审批下调到自动时，必须写明依据。
            if tier == "auto" and not override.get("reason"):
                raise PolicyError(f"下调到 auto 的覆写必须带 reason：{override!r}")

    def decide(self, tool, environment: str, target_count: int = 1) -> Decision:
        """对一次提议求值。tool 为 None 表示提议了未登记的工具。"""
        if tool is None:
            return Decision("deny", reasons=("未登记工具",))
        if tool.effect == "irreversible":
            return Decision("deny", reasons=("效果类别为 irreversible",))

        reasons = []
        tier = None
        override = self._find_override(tool.name, environment)
        if override is not None:
            tier = override["tier"]
            reasons.append(f"工具覆写：{tool.name}@{environment} -> {tier}")
        if tier is None:
            env_defaults = (
                (self._definition.get("environments") or {})
                .get(environment, {})
                .get("defaults")
                or {}
            )
            if tool.effect in env_defaults:
                tier = env_defaults[tool.effect]
                reasons.append(f"环境默认档：{environment}.{tool.effect} -> {tier}")
        if tier is None:
            tier = (self._definition.get("defaults") or {}).get(tool.effect)
            reasons.append(f"全局默认档：{tool.effect} -> {tier}")
        if tier is None:
            return Decision("deny", reasons=("策略未覆盖该效果类别",))

        constraints = self._definition.get("constraints") or {}
        limit = constraints.get("max_targets_per_call")
        if limit is not None and target_count > limit:
            reasons.append(f"目标数 {target_count} 超过单次上限 {limit}")
            if tier == "auto":
                tier = "approval"
                reasons.append("只读提议超限升为审批")

        approvers = 0
        if tier == "approval":
            approvers = 1
            env_rule = (self._definition.get("environments") or {}).get(environment, {})
            if tool.effect == "change" and env_rule.get("approvers_for_change"):
                approvers = env_rule["approvers_for_change"]
                reasons.append(f"生产变更批准人数：{approvers}")
        return Decision(tier, approvers_required=approvers, reasons=tuple(reasons))

    def _find_override(self, tool_name, environment):
        """覆写查找：工具+环境精确匹配优先，其次工具单条。"""
        fallback = None
        for override in self._definition.get("overrides") or []:
            if override.get("tool") != tool_name:
                continue
            if override.get("environment") == environment:
                return override
            if "environment" not in override and fallback is None:
                fallback = override
        return fallback

    @property
    def approval_ttl_seconds(self) -> int:
        constraints = self._definition.get("constraints") or {}
        return int(constraints.get("approval_ttl_seconds", 1800))
