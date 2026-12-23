"""聊天模式（第一阶段）：SSE 流式选品分析。

当前范围：
- 单轮请求，thread_id 仅回显，不读取历史；
- 口语归一化 + 缺槽追问 + 本地财务/风险规则；
- 不接 RAG，不产生 citation 事件；
- 不提供 simulate_error，retry_count 恒为 0；
- 旧的 /api/run 与 /api/analyze 不受影响。
"""
