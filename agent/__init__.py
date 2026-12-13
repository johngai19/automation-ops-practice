"""运维 Agent 专题代码（第六部分）。

agent 接入执行通道的完整链路：接入层（access）封装平台调用，
工具登记（tools）把平台模板投影为 agent 可见工具，
策略引擎（policy）做三档护栏判定，审批流（approval）管理变更批准，
受控执行器（executor）串起全链并处理失败、熔断与人工接管（failures）。
"""
