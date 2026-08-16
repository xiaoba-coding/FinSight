"""业务服务子包：/calc 财务计算引擎与 /rerank 重排服务。

- calc_service：白名单 AST 解释器，确定性执行 NL2Program（模块05）；
- rerank_service：DashScope 精排 + 规则分兜底（模块04）。

路由层（app/api/routes.py）经 run_in_executor 同步调用，避免阻塞事件循环。
"""
