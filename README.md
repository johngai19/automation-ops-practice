# automation-ops-practice

《自动化运维》配套代码仓库。书中出现的 playbook、流水线、GitOps 配置与专题代码全部出自本仓，读者按书中步骤可以完整复现。

## 环境

- ansible-core 2.22（控制端）
- Python 3.13 及以上（ansible-core 2.22 的控制端要求；测试与脚本部分同）

安装测试依赖：

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
```

## 目录

| 目录 | 内容 |
|---|---|
| `ansible/` | 贯穿案例的清单、playbook 与角色：基线期望状态、只读核查通道、应用服务角色、自有集合 |
| `semaphore/` | Semaphore 声明式定义与导入、审计导出工具 |
| `tools/` | 存量迁移工具：INI 清单转换器与样本 |
| `pipelines/` | GitLab CI 与 GitHub Actions 两套等价流水线（第三部分起） |
| `gitops/` | Argo CD 的 Application、ApplicationSet 与多环境分层目录（第四部分起） |
| `agent/` | 运维 Agent 专题代码：MCP 客户端、审批流、权限策略与评测（第六部分起） |
| `tests/` | 单元与集成测试：语法、清单与变量分层、幂等与收敛、权限模型、Semaphore 导入与审计、迁移工具 |

## 运行测试

```bash
pytest tests/
```

测试在本地沙箱目录中执行基线 playbook，不接触真实主机：首跑建立期望状态，人为制造漂移后复跑验证收敛，三跑验证零变更；只读核查 playbook 在状态完好时通过、文件缺失时报错且不做任何修复。

## 贯穿案例

案例系统为一家在线商城与仓储履约公司的多环境系统，含开发、预发、生产三套环境与应用、中间件两类主机。清单中的地址使用文档专用网段 192.0.2.0/24（RFC 5737），接入真实环境时替换为实际地址即可。
