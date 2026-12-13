"""工具登记：加载并校验工具登记表，向执行器提供工具查询与参数校验。

登记表是 agent 通道的单一事实来源：未登记的工具不存在，提议了也
会被执行器拒绝；登记内容（效果类别、参数表）在进程启动时全量校验，
登记表自身的错误在启动期暴露，不留到执行期。
"""
from dataclasses import dataclass, field
from pathlib import Path

import yaml

EFFECTS = ("read", "change", "irreversible")
PARAM_TYPES = ("string", "integer", "boolean")


class RegistryError(RuntimeError):
    """登记表结构错误，进程启动时抛出。"""


@dataclass(frozen=True)
class Parameter:
    name: str
    type: str
    required: bool
    description: str = ""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    template: str
    effect: str
    description: str = ""
    parameters: tuple = field(default_factory=tuple)


class ToolRegistry:
    """工具登记表：按名查询，校验参数，列出与平台模板的对应关系。"""

    def __init__(self, tools):
        self._tools = {tool.name: tool for tool in tools}

    @classmethod
    def load(cls, path):
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("tools"), list):
            raise RegistryError("登记表顶层必须含 tools 列表")
        tools = []
        seen = set()
        for raw in data["tools"]:
            tool = cls._parse_tool(raw)
            if tool.name in seen:
                raise RegistryError(f"工具名重复：{tool.name}")
            seen.add(tool.name)
            tools.append(tool)
        return cls(tools)

    @staticmethod
    def _parse_tool(raw):
        if not isinstance(raw, dict):
            raise RegistryError("工具条目必须是映射")
        name = raw.get("name")
        template = raw.get("template")
        effect = raw.get("effect")
        if not name or not template:
            raise RegistryError(f"工具条目缺 name 或 template：{raw!r}")
        if effect not in EFFECTS:
            raise RegistryError(f"工具 {name} 的 effect 非法：{effect!r}")
        parameters = []
        for param_name, spec in (raw.get("parameters") or {}).items():
            spec = spec or {}
            param_type = spec.get("type", "string")
            if param_type not in PARAM_TYPES:
                raise RegistryError(
                    f"工具 {name} 的参数 {param_name} 类型非法：{param_type!r}"
                )
            parameters.append(
                Parameter(
                    name=param_name,
                    type=param_type,
                    required=bool(spec.get("required", False)),
                    description=spec.get("description", ""),
                )
            )
        return ToolSpec(
            name=name,
            template=template,
            effect=effect,
            description=raw.get("description", ""),
            parameters=tuple(parameters),
        )

    def get(self, name):
        """按名取工具，未登记返回 None（由调用方按未登记处置）。"""
        return self._tools.get(name)

    def names(self):
        return sorted(self._tools)

    def __len__(self):
        return len(self._tools)

    def validate_arguments(self, tool: ToolSpec, arguments: dict):
        """校验一次提议的参数：必填齐备、无未登记参数、类型相符。

        返回问题列表，空列表表示通过。类型按登记表的三值校验，
        布尔与整数在 Python 里同源，整数校验显式排除布尔。
        """
        problems = []
        known = {param.name: param for param in tool.parameters}
        for key in arguments:
            if key not in known:
                problems.append(f"未登记参数：{key}")
        for param in tool.parameters:
            if param.name not in arguments:
                if param.required:
                    problems.append(f"缺必填参数：{param.name}")
                continue
            value = arguments[param.name]
            if param.type == "string" and not isinstance(value, str):
                problems.append(f"参数 {param.name} 应为 string")
            elif param.type == "integer" and (
                not isinstance(value, int) or isinstance(value, bool)
            ):
                problems.append(f"参数 {param.name} 应为 integer")
            elif param.type == "boolean" and not isinstance(value, bool):
                problems.append(f"参数 {param.name} 应为 boolean")
        return problems

    def reconcile_templates(self, platform_template_names):
        """与平台模板清单对账：返回登记了但平台不存在的工具名列表。

        模板在平台侧被删除或改名时，对账先于执行暴露，
        命中的工具在对账修复前不可执行（由执行器按未登记处置）。
        """
        platform = set(platform_template_names)
        return sorted(
            tool.name for tool in self._tools.values() if tool.template not in platform
        )
