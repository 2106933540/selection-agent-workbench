"""POST /api/chat/stream：聊天模式第二阶段的 SSE 接口。

事件：status / tool / retry / citation / card / token / trace / done / error
能力：本地 RAG 依据、thread 记忆、simulate_error 错误回灌与 fallback。
旧的 /api/run（及兼容别名 /api/analyze）不受影响。
"""

from __future__ import annotations

import json
import queue
import threading
from typing import Any

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from app.chat.nodes import ChatGraph
from app.chat.schemas import ChatRequest
from app.chat.state import ChatState
from app.usage import usage_summary
from app.usage_tracker import usage_scope

router = APIRouter(prefix="/api", tags=["chat"])


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


@router.post("/chat/stream")
def chat_stream(request: ChatRequest) -> StreamingResponse:
    state = ChatState.from_request(request)

    events_queue: queue.Queue[tuple[str | None, dict[str, Any]]] = queue.Queue()

    def worker() -> None:
        # 固定在工作线程内收集 usage，避免同步 StreamingResponse 跨上下文迭代时丢失上下文。
        with usage_scope() as usage:
            try:
                for event, data in ChatGraph(state).run():
                    if event == "done":
                        data = {**data, "usage": usage_summary(usage)}
                    events_queue.put((event, data))
            except Exception as exc:  # 兜底：任何节点异常都要给出可读错误与收尾
                state.final_status = "fallback"
                message = f"{exc.__class__.__name__}: {exc}"
                state.log(node="error", event_type="error", message=message)
                events_queue.put(("error", {"message": message}))
                events_queue.put(("done", {"status": "fallback", "thread_id": state.thread_id, "usage": usage_summary(usage)}))
            finally:
                events_queue.put((None, {}))

    threading.Thread(target=worker, daemon=True).start()

    def event_stream():
        while True:
            event, data = events_queue.get()
            if event is None:
                break
            yield _sse(event, data)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
