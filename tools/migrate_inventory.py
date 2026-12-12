#!/usr/bin/env python3
"""存量清单迁移工具：把 INI 式旧清单转换为分层 YAML 清单。

旧清单的典型形态是单文件 INI：分组按职能或环境混杂命名，变量写在
[group:vars] 段与主机行尾，同一主机的变量可能在多处出现且取值冲突。
本工具的转换规则：

1. 主机名按「环境-职能-序号」拆分，生成环境组与职能组两个维度；
   拆不出的主机列入报告，不静默丢弃。
2. [group:vars] 的变量按组名映射到目标分组；主机行尾变量进入 host_vars。
3. 同一变量在同一主机上出现两个不同取值时报错退出，冲突必须由人
   裁决后写进源清单再重跑，工具不替人选值。
4. 转换结果与 inventories/case 的结构一致，可直接被 ansible-inventory 加载。

用法：
    python3 migrate_inventory.py legacy.ini --output hosts.yml
"""
import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ENV_PREFIX = {"dev": "dev", "stg": "staging", "staging": "staging", "prod": "prod"}
FUNC_TOKEN = {"app": "app", "mw": "middleware", "middleware": "middleware"}
HOST_NAME = re.compile(r"^(dev|stg|staging|prod)-([a-z]+)-(\d+)$")


class MigrationError(RuntimeError):
    """源清单存在冲突或不可解析内容时抛出，消息指明位置。"""


@dataclass
class LegacyInventory:
    groups: dict = field(default_factory=dict)  # 组名 -> [主机名]
    group_vars: dict = field(default_factory=dict)  # 组名 -> {变量: 值}
    host_vars: dict = field(default_factory=dict)  # 主机名 -> {变量: 值}
    children: dict = field(default_factory=dict)  # 组名 -> [子组名]


def _parse_kv(token: str, where: str) -> tuple:
    if "=" not in token:
        raise MigrationError(f"{where}：无法解析的变量片段 {token!r}")
    key, value = token.split("=", 1)
    return key.strip(), value.strip()


def _coerce(value: str):
    """把 INI 中的字符串取值还原为布尔、整数或原字符串。

    还原规则刻意收窄：只有纯整数才转数值；带前导零的数字串
    （045、007）保持字符串——这类取值多为编号与代码，转成整数
    会丢掉前导零且改变后续比较的语义；带小数点的串（1.20、2.5）
    同样保持字符串，避免版本号被还原成浮点数后 1.20 与 1.2 相等。
    """
    lowered = value.lower()
    if lowered in ("true", "yes"):
        return True
    if lowered in ("false", "no"):
        return False
    if re.fullmatch(r"-?\d+", value):
        digits = value.lstrip("-")
        if len(digits) > 1 and digits.startswith("0"):
            return value
        return int(value)
    return value


def parse_ini(text: str) -> LegacyInventory:
    """解析 Ansible INI 清单文本。重复定义同一变量且取值冲突时报错。"""
    legacy = LegacyInventory()
    section = None  # (组名, 种类) 种类为 hosts、vars、children
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            header = line[1:-1].strip()
            if ":" in header:
                name, kind = header.split(":", 1)
                section = (name.strip(), kind.strip())
            else:
                section = (header, "hosts")
            continue
        if section is None:
            raise MigrationError(f"第 {lineno} 行出现在任何分组段之前")
        group, kind = section
        where = f"第 {lineno} 行 [{group}:{kind}]"
        if kind == "children":
            legacy.children.setdefault(group, []).append(line)
        elif kind == "vars":
            key, value = _parse_kv(line, where)
            bucket = legacy.group_vars.setdefault(group, {})
            if key in bucket and bucket[key] != _coerce(value):
                raise MigrationError(f"{where}：分组变量 {key} 重复定义且取值冲突")
            bucket[key] = _coerce(value)
        else:
            tokens = line.split()
            host = tokens[0]
            legacy.groups.setdefault(group, [])
            if host not in legacy.groups[group]:
                legacy.groups[group].append(host)
            bucket = legacy.host_vars.setdefault(host, {})
            for token in tokens[1:]:
                key, value = _parse_kv(token, where)
                if key in bucket and bucket[key] != _coerce(value):
                    raise MigrationError(f"{where}：主机 {host} 的变量 {key} 取值冲突")
                bucket[key] = _coerce(value)
    return legacy


@dataclass
class MigrationResult:
    inventory: dict
    unclassified: list = field(default_factory=list)


def convert(legacy: LegacyInventory) -> MigrationResult:
    """按命名规则生成环境与职能两个维度的分层清单。"""
    env_groups: dict = {}
    func_groups: dict = {}
    unclassified: list = []
    all_hosts = set()
    for hosts in legacy.groups.values():
        all_hosts.update(hosts)

    for host in sorted(all_hosts):
        match = HOST_NAME.match(host)
        if not match:
            unclassified.append(host)
            continue
        env = ENV_PREFIX[match.group(1)]
        func = FUNC_TOKEN.get(match.group(2))
        if func is None:
            unclassified.append(host)
            continue
        env_groups.setdefault(env, []).append(host)
        func_groups.setdefault(func, []).append(host)

    children = {}
    for env, hosts in sorted(env_groups.items()):
        children[env] = {"hosts": {host: _host_entry(host, legacy) for host in hosts}}
    for func, hosts in sorted(func_groups.items()):
        children[func] = {"hosts": {host: None for host in hosts}}
    return MigrationResult(inventory={"all": {"children": children}}, unclassified=unclassified)


def _host_entry(host: str, legacy: LegacyInventory):
    """主机在环境组下的条目：带 ansible_host 时给出地址，其余变量进 host_vars 说明。"""
    variables = legacy.host_vars.get(host, {})
    address = variables.get("ansible_host")
    if address is None:
        return None
    return {"ansible_host": address}


def host_vars_of(legacy: LegacyInventory) -> dict:
    """提取需要落到 host_vars 文件的主机变量（不含 ansible_host 本身）。"""
    result = {}
    for host, variables in sorted(legacy.host_vars.items()):
        rest = {k: v for k, v in variables.items() if k != "ansible_host"}
        if rest:
            result[host] = rest
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="把 INI 式旧清单转换为分层 YAML 清单")
    parser.add_argument("source", help="旧清单 INI 文件")
    parser.add_argument("--output", required=True, help="输出 YAML 路径")
    args = parser.parse_args()

    legacy = parse_ini(Path(args.source).read_text(encoding="utf-8"))
    result = convert(legacy)
    Path(args.output).write_text(
        yaml.safe_dump(result.inventory, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    total = sum(len(g["hosts"]) for g in result.inventory["all"]["children"].values())
    print(f"已转换分组条目 {total} 条，输出 {args.output}")
    extra = host_vars_of(legacy)
    if extra:
        print(f"另有 {len(extra)} 台主机的变量需落 host_vars：{', '.join(extra)}")
    if result.unclassified:
        print(f"未能按命名规则分类的主机：{', '.join(result.unclassified)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
