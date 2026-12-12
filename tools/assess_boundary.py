"""GitOps 适用边界判定（第 20 章）。

按章内登记的核查表逐项判定一个系统是否适合纳入 GitOps 管辖：
每项给出 pass、partial 或 fail 与权重，两项否决项任一为 fail 时
结论直接为不采用；其余情形按加权得分分档，得分不低于 0.85 为
全面采用，0.5 至 0.85 为部分采用，低于 0.5 为不采用。

判定文件为 YAML，形态见 tools/fixtures/boundary/ 下的示例。
命令行运行输出逐项结论与总判定，判定文件结构不完整时以退出码 2
结束并逐条打印问题，不给出判定结论。
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

VERDICT_SCORE = {"pass": 1.0, "partial": 0.5, "fail": 0.0}
FULL_ADOPTION_THRESHOLD = 0.85
PARTIAL_ADOPTION_THRESHOLD = 0.5


def load_assessment(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ValueError("判定文件顶层必须是映射")
    return data


def structure_problems(assessment: dict) -> list[str]:
    """判定文件的结构完整性：系统名在位，每项的标识、权重与结论齐备。"""
    problems = []
    if not assessment.get("system"):
        problems.append("缺少 system 字段")
    criteria = assessment.get("criteria")
    if not isinstance(criteria, list) or not criteria:
        problems.append("criteria 必须是非空列表")
        return problems
    seen = set()
    for item in criteria:
        if not isinstance(item, dict):
            problems.append(f"判定项不是映射：{item!r}")
            continue
        cid = item.get("id")
        if not cid:
            problems.append("判定项缺少 id")
            continue
        if cid in seen:
            problems.append(f"判定项 id 重复：{cid}")
        seen.add(cid)
        if item.get("verdict") not in VERDICT_SCORE:
            problems.append(f"{cid}: verdict 必须是 pass、partial 或 fail 之一")
        weight = item.get("weight")
        if not isinstance(weight, (int, float)) or weight <= 0:
            problems.append(f"{cid}: weight 必须是正数")
        if not item.get("note"):
            problems.append(f"{cid}: 缺少 note 说明")
    return problems


def evaluate(assessment: dict) -> dict:
    """计算加权得分与结论。调用方须先经 structure_problems 校验。"""
    total_weight = 0.0
    weighted_score = 0.0
    veto_failures = []
    rows = []
    for item in assessment["criteria"]:
        weight = float(item["weight"])
        score = VERDICT_SCORE[item["verdict"]]
        total_weight += weight
        weighted_score += weight * score
        if item.get("veto") and item["verdict"] == "fail":
            veto_failures.append(item["id"])
        rows.append(
            {
                "id": item["id"],
                "verdict": item["verdict"],
                "weight": weight,
                "veto": bool(item.get("veto")),
                "contribution": weight * score,
            }
        )
    ratio = weighted_score / total_weight if total_weight else 0.0
    if veto_failures:
        conclusion = "不采用"
    elif ratio >= FULL_ADOPTION_THRESHOLD:
        conclusion = "全面采用"
    elif ratio >= PARTIAL_ADOPTION_THRESHOLD:
        conclusion = "部分采用"
    else:
        conclusion = "不采用"
    return {
        "system": assessment.get("system"),
        "score": ratio,
        "conclusion": conclusion,
        "veto_failures": veto_failures,
        "rows": rows,
    }


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("用法：assess_boundary.py <判定文件.yaml>")
        return 2
    assessment = load_assessment(Path(argv[1]))
    problems = structure_problems(assessment)
    if problems:
        for problem in problems:
            print(problem)
        return 2
    result = evaluate(assessment)
    print(f"系统：{result['system']}")
    for row in result["rows"]:
        veto = "，否决项" if row["veto"] else ""
        print(f"{row['id']}：{row['verdict']}（权重 {row['weight']:g}{veto}）")
    print(f"加权得分：{result['score']:.3f}")
    if result["veto_failures"]:
        print(f"否决项未通过：{'、'.join(result['veto_failures'])}")
    print(f"结论：{result['conclusion']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
