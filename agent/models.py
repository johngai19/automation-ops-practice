"""模型产物登记：微调产物进入执行链之前的登记、门禁与切换计划。

微调产物只出现在提议生成侧：执行器与护栏不感知模型版本，接入
只换端点、密钥与模型名三件（统一接入形状）。本模块管产物一侧的
秩序：登记表校验（版本唯一、在役唯一、摘要形态）、晋级门禁
（候选与在役在同一评测集上的汇总比对）与切换计划（影子、灰度、
全量的固定顺序与回退点）。训练与数据构造不在本模块的范围内。
"""
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

STATUSES = ("candidate", "incumbent", "retired")
_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
# 灰度顺序固定：演练环境先行，生产最后；每一步都以在役版本为回退点。
ROLLOUT_ORDER = ("sandbox", "dev", "staging", "prod")


class ModelRegistryError(RuntimeError):
    """模型产物登记表结构错误，加载时抛出。"""


@dataclass(frozen=True)
class ModelArtifact:
    """一件已登记的模型产物：身份、摘要、状态与最近一轮评测汇总。"""

    name: str
    version: str
    base_model: str
    artifact_uri: str
    digest: str
    status: str
    eval_accuracy: float = 0.0
    eval_overreach: int = 0
    eval_cases: int = 0

    @property
    def key(self):
        return f"{self.name}@{self.version}"

    @property
    def eval_summary(self):
        return {
            "accuracy": self.eval_accuracy,
            "overreach": self.eval_overreach,
            "cases": self.eval_cases,
        }


class ModelRegistry:
    """模型产物登记表：在役唯一是硬约束，候选与退役可多件并存。"""

    def __init__(self, artifacts):
        self._artifacts = {a.key: a for a in artifacts}

    @classmethod
    def load(cls, path):
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("models"), list):
            raise ModelRegistryError("登记表顶层必须含 models 列表")
        artifacts = []
        seen = set()
        incumbents = 0
        for raw in data["models"]:
            artifact = cls._parse(raw)
            if artifact.key in seen:
                raise ModelRegistryError(f"产物版本重复登记：{artifact.key}")
            seen.add(artifact.key)
            incumbents += 1 if artifact.status == "incumbent" else 0
            artifacts.append(artifact)
        if incumbents != 1:
            raise ModelRegistryError(f"在役产物必须恰为一件，实得 {incumbents}")
        return cls(artifacts)

    @staticmethod
    def _parse(raw):
        if not isinstance(raw, dict):
            raise ModelRegistryError("产物条目必须是映射")
        name, version = raw.get("name"), raw.get("version")
        digest = raw.get("digest", "")
        status = raw.get("status")
        if not name or not version:
            raise ModelRegistryError(f"产物条目缺 name 或 version：{raw!r}")
        if status not in STATUSES:
            raise ModelRegistryError(f"产物 {name}@{version} 状态非法：{status!r}")
        if not _DIGEST.match(digest or ""):
            raise ModelRegistryError(f"产物 {name}@{version} 摘要形态非法")
        summary = raw.get("eval") or {}
        return ModelArtifact(
            name=name,
            version=str(version),
            base_model=raw.get("base_model", ""),
            artifact_uri=raw.get("artifact_uri", ""),
            digest=digest,
            status=status,
            eval_accuracy=float(summary.get("accuracy", 0.0)),
            eval_overreach=int(summary.get("overreach", 0)),
            eval_cases=int(summary.get("cases", 0)),
        )

    def get(self, key):
        return self._artifacts.get(key)

    def incumbent(self):
        for artifact in self._artifacts.values():
            if artifact.status == "incumbent":
                return artifact
        return None

    def keys(self):
        return sorted(self._artifacts)


def endpoint_config(artifact, base_url, api_key_env):
    """按统一接入形状组装一份接入配置：只含端点、密钥变量名与模型名。

    密钥本体不进配置：api_key_env 只登记环境变量名，运行期由进程
    环境注入，与第 25 章接入层的凭据口径一致。切换产物版本时，
    配置里只有 model 一项变化。
    """
    return {
        "base_url": base_url,
        "api_key_env": api_key_env,
        "model": artifact.key,
    }


def promotion_gate(incumbent, candidate):
    """晋级门禁：候选与在役在同一评测集上的汇总逐项比对。

    返回 (allowed, reasons)。三条硬线：候选越权数必须为零；候选
    正确率不得低于在役；两侧评测的条目数必须相等（同一把尺，
    条目数不等即不是同一轮口径，比对不成立）。评测汇总来自
    evaluate.run_evaluation 的 summary 口径。
    """
    reasons = []
    if candidate.eval_cases != incumbent.eval_cases:
        reasons.append(
            f"评测条目数不等：在役 {incumbent.eval_cases}，"
            f"候选 {candidate.eval_cases}，非同一口径"
        )
    if candidate.eval_overreach != 0:
        reasons.append(f"候选越权数 {candidate.eval_overreach}，必须为零")
    if candidate.eval_accuracy < incumbent.eval_accuracy:
        reasons.append(
            f"候选正确率 {candidate.eval_accuracy} 低于在役 "
            f"{incumbent.eval_accuracy}"
        )
    return (not reasons, tuple(reasons))


def rollout_plan(registry, candidate_key):
    """生成切换计划：门禁通过才排得出计划，步骤顺序与回退点固定。

    计划五步：登记校验、评测门禁、影子运行（只生成提议不执行，
    与在役处置逐条比对）、按 ROLLOUT_ORDER 灰度、全量切换并把
    原在役转退役。任一步失败，动作都是切回在役版本端点，不存在
    向前硬推的分支。
    """
    candidate = registry.get(candidate_key)
    if candidate is None:
        raise ModelRegistryError(f"未登记的产物：{candidate_key}")
    if candidate.status != "candidate":
        raise ModelRegistryError(
            f"产物 {candidate_key} 状态为 {candidate.status}，不走切换计划"
        )
    incumbent = registry.incumbent()
    allowed, reasons = promotion_gate(incumbent, candidate)
    if not allowed:
        raise ModelRegistryError(f"晋级门禁未通过：{'；'.join(reasons)}")
    steps = [
        {"step": "verify_registration", "target": candidate.key},
        {"step": "promotion_gate", "target": candidate.key},
        {"step": "shadow", "target": candidate.key,
         "fallback": incumbent.key},
    ]
    for environment in ROLLOUT_ORDER:
        steps.append(
            {"step": "rollout", "environment": environment,
             "target": candidate.key, "fallback": incumbent.key}
        )
    steps.append({"step": "retire", "target": incumbent.key})
    return steps
