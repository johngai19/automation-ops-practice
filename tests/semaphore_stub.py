"""Semaphore API 的内存替身：实现导入器与审计导出用到的端点子集。

替身只存在于测试进程内，行为按 Semaphore 2.x 的接口形状实现：
对象按项目隔离，创建返回带 id 的对象，更新按 id 定位。
请求计数暴露给测试，用于断言导入器的幂等性（第二次导入零写请求）。
"""
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

COLLECTIONS = ("repositories", "inventory", "environment", "templates")


class StubState:
    def __init__(self):
        self.projects = []
        self.children = {name: {} for name in COLLECTIONS}  # name -> {project_id: [items]}
        self.keys = {}  # project_id -> [keys]
        self.tasks = {}
        self.next_id = 100
        self.write_count = 0

    def alloc_id(self):
        self.next_id += 1
        return self.next_id


def _make_handler(state: StubState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # 测试输出保持安静
            pass

        def _send(self, code, payload):
            body = json.dumps(payload).encode("utf-8") if payload is not None else b""
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self):
            length = int(self.headers.get("Content-Length") or 0)
            if not length:
                return {}
            return json.loads(self.rfile.read(length).decode("utf-8"))

        def _auth_ok(self):
            return (self.headers.get("Authorization") or "").startswith("Bearer ")

        def do_GET(self):
            if not self._auth_ok():
                return self._send(401, {"error": "unauthorized"})
            if self.path == "/api/projects":
                return self._send(200, state.projects)
            match = re.fullmatch(r"/api/project/(\d+)/(repositories|inventory|environment|templates|tasks|keys)", self.path)
            if match:
                project_id, kind = int(match.group(1)), match.group(2)
                if kind == "tasks":
                    return self._send(200, state.tasks.get(project_id, []))
                if kind == "keys":
                    return self._send(200, state.keys.get(project_id, []))
                return self._send(200, state.children[kind].get(project_id, []))
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._auth_ok():
                return self._send(401, {"error": "unauthorized"})
            payload = self._body()
            if self.path == "/api/projects":
                state.write_count += 1
                item = dict(payload, id=state.alloc_id())
                state.projects.append(item)
                # 与真实平台一致：项目创建时自带一个 None 密钥
                state.keys[item["id"]] = [
                    {"id": state.alloc_id(), "name": "None", "type": "none",
                     "project_id": item["id"]}
                ]
                return self._send(200, item)
            match = re.fullmatch(r"/api/project/(\d+)/(repositories|inventory|environment|templates|tasks)", self.path)
            if match:
                project_id, kind = int(match.group(1)), match.group(2)
                # 与真实平台一致：仓库创建时 ssh_key_id 为空返回 404
                if kind == "repositories" and payload.get("ssh_key_id") is None:
                    return self._send(404, {"error": "not found"})
                # 与真实平台一致：模板 arguments 必须是合法 JSON 字符串
                if kind == "templates":
                    try:
                        json.loads(payload.get("arguments", ""))
                    except (TypeError, ValueError):
                        return self._send(400, {"error": "template arguments must be valid JSON"})
                state.write_count += 1
                item = dict(payload, id=state.alloc_id())
                if kind == "tasks":
                    item.setdefault("status", "waiting")
                    state.tasks.setdefault(project_id, []).append(item)
                else:
                    state.children[kind].setdefault(project_id, []).append(item)
                return self._send(200, item)
            return self._send(404, {"error": "not found"})

        def do_PUT(self):
            if not self._auth_ok():
                return self._send(401, {"error": "unauthorized"})
            payload = self._body()
            match = re.fullmatch(r"/api/project/(\d+)/(environment|templates)/(\d+)", self.path)
            if match:
                project_id, kind, item_id = int(match.group(1)), match.group(2), int(match.group(3))
                state.write_count += 1
                items = state.children[kind].get(project_id, [])
                for index, item in enumerate(items):
                    if item["id"] == item_id:
                        items[index] = dict(payload, id=item_id)
                        return self._send(200, items[index])
                return self._send(404, {"error": "not found"})
            return self._send(404, {"error": "not found"})

    return Handler


class StubSemaphore:
    """在随机端口上启动替身服务，测试结束时关闭。"""

    def __init__(self):
        self.state = StubState()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(self.state))
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def start(self):
        import threading

        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
