"""Semaphore HTTP API 客户端。

只封装本书用到的端点：项目、仓库、清单、环境、模板与任务。
认证使用 API 令牌（Authorization: Bearer），令牌由调用方经环境变量
SEMAPHORE_API_TOKEN 注入，不写进任何定义文件。
"""
import json
import urllib.error
import urllib.request


class SemaphoreError(RuntimeError):
    """API 返回非 2xx 或响应不可解析时抛出，消息带端点与状态码。"""


class SemaphoreClient:
    def __init__(self, base_url: str, token: str, timeout: int = 30):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    # 基础请求 ------------------------------------------------------------
    def _request(self, method: str, path: str, payload=None):
        url = f"{self.base_url}{path}"
        data = None
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
        }
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise SemaphoreError(f"{method} {path} 返回 {exc.code}：{detail}") from exc
        except urllib.error.URLError as exc:
            raise SemaphoreError(f"{method} {path} 连接失败：{exc.reason}") from exc
        if not body.strip():
            return None
        try:
            return json.loads(body)
        except json.JSONDecodeError as exc:
            raise SemaphoreError(f"{method} {path} 响应不是 JSON") from exc

    # 项目 ----------------------------------------------------------------
    def list_projects(self):
        return self._request("GET", "/api/projects") or []

    def create_project(self, payload):
        return self._request("POST", "/api/projects", payload)

    # 访问密钥 --------------------------------------------------------------
    def list_keys(self, project_id: int):
        return self._request("GET", f"/api/project/{project_id}/keys") or []

    # 仓库 ----------------------------------------------------------------
    def list_repositories(self, project_id: int):
        return self._request("GET", f"/api/project/{project_id}/repositories") or []

    def create_repository(self, project_id: int, payload):
        return self._request("POST", f"/api/project/{project_id}/repositories", payload)

    # 清单 ----------------------------------------------------------------
    def list_inventory(self, project_id: int):
        return self._request("GET", f"/api/project/{project_id}/inventory") or []

    def create_inventory(self, project_id: int, payload):
        return self._request("POST", f"/api/project/{project_id}/inventory", payload)

    # 环境（变量组） -------------------------------------------------------
    def list_environments(self, project_id: int):
        return self._request("GET", f"/api/project/{project_id}/environment") or []

    def create_environment(self, project_id: int, payload):
        return self._request("POST", f"/api/project/{project_id}/environment", payload)

    def update_environment(self, project_id: int, environment_id: int, payload):
        return self._request(
            "PUT", f"/api/project/{project_id}/environment/{environment_id}", payload
        )

    # 模板 ----------------------------------------------------------------
    def list_templates(self, project_id: int):
        return self._request("GET", f"/api/project/{project_id}/templates") or []

    def create_template(self, project_id: int, payload):
        return self._request("POST", f"/api/project/{project_id}/templates", payload)

    def update_template(self, project_id: int, template_id: int, payload):
        return self._request(
            "PUT", f"/api/project/{project_id}/templates/{template_id}", payload
        )

    # 任务 ----------------------------------------------------------------
    def list_tasks(self, project_id: int):
        return self._request("GET", f"/api/project/{project_id}/tasks") or []

    def run_task(self, project_id: int, payload):
        return self._request("POST", f"/api/project/{project_id}/tasks", payload)
