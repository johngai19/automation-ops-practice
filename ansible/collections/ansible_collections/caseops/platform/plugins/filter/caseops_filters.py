"""caseops.platform 集合的过滤器插件。

提供 caseops_name 过滤器：由业务键与环境名推导确定性资源名。
同一业务键在同一环境永远得到同一名字，重复执行命中已有对象，
不产生时间戳或随机后缀。命名规则见第 2 章的确定性命名一节。
"""
import re

_INVALID = re.compile(r"[^a-z0-9-]+")


def _slugify(value: str) -> str:
    """把任意字符串压成小写连字符 slug：非法字符合并为单个连字符。"""
    slug = _INVALID.sub("-", str(value).strip().lower())
    return slug.strip("-").strip("-")


def caseops_name(business_key: str, env_name: str) -> str:
    """由业务键与环境名生成确定性名字，形如 caseapp-prod。

    环境后缀已存在时不重复追加，保证过滤器本身幂等。
    """
    key = _slugify(business_key)
    env = _slugify(env_name)
    if not key or not env:
        raise ValueError("业务键与环境名都不能为空")
    suffix = f"-{env}"
    if key.endswith(suffix):
        return key
    return f"{key}{suffix}"


class FilterModule:
    """Ansible 过滤器插件入口。"""

    def filters(self):
        return {"caseops_name": caseops_name}
