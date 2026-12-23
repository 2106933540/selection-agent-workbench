"""手写 ReAct Agent 运行时（state / registry / loop）。

不依赖 LangChain：循环、熔断、校验回灌均为显式代码，便于录屏讲解；
state/node/条件边概念与 LangGraph 一一对应，映射关系见 docs/agent-flow.md。
"""
