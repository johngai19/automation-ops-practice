"""测试公共设施：定位仓库与 Ansible 可执行文件，封装子进程调用。

测试只在本机沙箱目录中运行 playbook，不连接任何真实主机：
清单类测试使用案例清单做结构解析，执行类测试使用 localhost 本地连接，
期望状态落在 pytest 的 tmp_path 沙箱根下。
"""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
ANSIBLE_DIR = REPO_ROOT / "ansible"


def _find_binary(name: str) -> str:
    """优先取当前虚拟环境 bin 目录下的可执行文件，其次取 PATH。"""
    candidate = Path(sys.executable).parent / name
    if candidate.exists():
        return str(candidate)
    found = shutil.which(name)
    if found:
        return found
    raise RuntimeError(f"找不到 {name}，请先按 requirements-dev.txt 安装依赖")


@pytest.fixture(scope="session")
def ansible_playbook() -> str:
    return _find_binary("ansible-playbook")


@pytest.fixture(scope="session")
def ansible_inventory() -> str:
    return _find_binary("ansible-inventory")


def run_cmd(args, cwd, extra_env=None):
    """运行命令并返回 CompletedProcess，输出合并为文本便于断言与排错。"""
    import os

    env = dict(os.environ)
    env["ANSIBLE_NOCOWS"] = "1"
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        args,
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
