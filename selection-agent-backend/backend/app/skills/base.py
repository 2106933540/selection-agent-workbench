"""Skill 基类与统一契约。

每个 Skill 声明 JSON Schema 入参，由 Agent 运行时读取后交给 LLM 做工具规划；
run() 只返回 SkillResult，绝不向调用方抛裸异常——这是容错机制的第一道闸。
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.schemas import SkillResult

InputModel = TypeVar("InputModel", bound=BaseModel)


def validate_input(model: type[InputModel], params: dict[str, Any]) -> tuple[InputModel | None, SkillResult | None]:
    """Pydantic 入参校验：失败时返回结构化错误，由 Agent 回灌给模型修正。"""
    try:
        return model.model_validate(params or {}), None
    except ValidationError as exc:
        return None, SkillResult(
            ok=False,
            error=f"入参校验失败：{exc.errors(include_url=False)}",
            error_type="validation_error",
        )


class Skill:
    name: str = ""
    description: str = ""
    input_schema: dict[str, Any] = {}

    def run(self, params: dict[str, Any], context: dict[str, Any] | None = None) -> SkillResult:
        raise NotImplementedError

    def safe_run(
        self,
        params: dict[str, Any],
        context: dict[str, Any] | None = None,
        retry: int = 0,
        retry_on: tuple[type[Exception], ...] = (TimeoutError, ConnectionError),
    ) -> SkillResult:
        """带有限重试的执行入口，异常一律转成结构化 SkillResult。"""
        attempt = 0
        while True:
            started = time.perf_counter()
            try:
                result = self.run(params, context or {})
                result.duration_ms = int((time.perf_counter() - started) * 1000)
                return result
            except retry_on as exc:  # 瞬时错误：回灌重试
                attempt += 1
                if attempt > retry:
                    return SkillResult(
                        ok=False,
                        error=f"重试 {attempt} 次后仍失败：{exc}",
                        error_type="transient_error",
                        duration_ms=int((time.perf_counter() - started) * 1000),
                    )
            except Exception as exc:  # 确定性错误：不重试，直接结构化
                return SkillResult(
                    ok=False,
                    error=str(exc),
                    error_type=exc.__class__.__name__,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                )


# 函数式 Skill 的最小注册单元
class FunctionSkill(Skill):
    def __init__(
        self,
        name: str,
        description: str,
        input_schema: dict[str, Any],
        func: Callable[[dict[str, Any], dict[str, Any]], SkillResult],
    ) -> None:
        self.name = name
        self.description = description
        self.input_schema = input_schema
        self._func = func

    def run(self, params: dict[str, Any], context: dict[str, Any] | None = None) -> SkillResult:
        return self._func(params, context or {})
