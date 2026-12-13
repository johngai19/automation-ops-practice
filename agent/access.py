"""接入层：以统一形状封装 Semaphore 平台 API 的调用。

接入形状的约定与全书的模型接入形状一致：端点地址、凭据、项目编号
三件经环境变量注入，切换平台实例时只改这三件，工具层与策略层不动。
传输实现收在本模块内：当前落地传输为平台 REST API；MCP 传输按同一
方法面接入时，替换本模块即可，登记表与策略定义不随传输变化。
"""
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass

ENV_BASE_URL = "OPS_AGENT_BASE_URL"
ENV_API_TOKEN = "OPS_AGENT_API_TOKEN"
ENV_PROJECT_ID = "OPS_AGENT_PROJECT_ID"
ENV_TIMEOUT = "OPS_AGENT_TIMEOUT"


class AccessError(RuntimeError):
    """接入层错误：带 HTTP 状态与端点，供第 27 章的失败分类使用。"""

    def __init__(self, message, status=None, endpoint=""):
        super().__init__(message)
        self.status = status
        self.endpoint = endpoint


@dataclass(frozen=True)
class AccessConfig:
    """接入配置：端点、凭据与项目编号，凭据只从环境变量进入进程。"""

    base_url: str
    api_token: str
    project_id: int
    timeout: float = 30.0

    @classmethod
    def from_env(cls, environ=None):
        env = os.environ if environ is None else environ
        missing = [
            name
            for name in (ENV_BASE_URL, ENV_API_TOKEN, ENV_PROJECT_ID)
            if not env.get(name)
        ]
        if missing:
            raise AccessError(f"接入配置缺项：{', '.join(missing)}")
        return cls(
            base_url=env[ENV_BASE_URL].rstrip("/"),
            api_token=env[ENV_API_TOKEN],
            project_id=int(env[ENV_PROJECT_ID]),
            timeout=float(env.get(ENV_TIMEOUT, "30")),
        )


class SemaphoreAccess:
    """Semaphore 平台 API 的最小客户端，只覆盖 agent 通道用到的端点。

    模板读取、任务启动与任务查询三类调用。任务查询按项目任务列表
    定位单个任务，与平台任务历史的读取口径一致，查询结果直接进
    第 23 章的审计来源。
    """

    def __init__(self, config: AccessConfig, opener=None):
        self._config = config
        self._opener = opener or urllib.request.urlopen

    def _request(self, method, path, payload=None):
        url = f"{self._config.base_url}{path}"
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("Authorization", f"Bearer {self._config.api_token}")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with self._opener(request, timeout=self._config.timeout) as response:
                body = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            raise AccessError(
                f"平台返回 {exc.code}：{path}", status=exc.code, endpoint=path
            ) from exc
        except urllib.error.URLError as exc:
            raise AccessError(f"平台不可达：{exc.reason}", endpoint=path) from exc
        return json.loads(body) if body else None

    def list_templates(self):
        """列出项目内全部模板，工具登记的对账以此为准。"""
        return self._request("GET", f"/api/project/{self._config.project_id}/templates")

    def list_tasks(self):
        """列出项目任务历史，最新在前与否由平台决定，调用方按 id 定位。"""
        return self._request("GET", f"/api/project/{self._config.project_id}/tasks")

    def run_template(self, template_id, message="", environment=None):
        """启动一次模板执行，返回平台分配的任务对象。

        environment 为本次执行的 extra vars 取值（字典），以 JSON 字符串
        随任务提交；固定取值仍在平台环境对象里，本参数只承载逐次取值。
        """
        payload = {"template_id": template_id, "message": message}
        if environment:
            payload["environment"] = json.dumps(environment, ensure_ascii=False)
        return self._request(
            "POST", f"/api/project/{self._config.project_id}/tasks", payload
        )

    def get_task(self, task_id):
        """按编号取单个任务，任务不存在时抛 AccessError。"""
        for task in self.list_tasks():
            if task.get("id") == task_id:
                return task
        raise AccessError(f"任务不存在：{task_id}", endpoint="tasks")
