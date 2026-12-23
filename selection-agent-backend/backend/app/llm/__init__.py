"""LLM 适配层：统一 Mock 与 DeepSeek 两种后端，Agent 循环只依赖协议不依赖厂商。"""

from app.config import settings
from app.llm.base import ChatMessage, ToolCall
from app.llm.deepseek import DeepSeekClient
from app.llm.mock import MockLLMClient


def get_real_llm_client():
    """返回真实模型客户端；未配置时明确失败，不伪装成真实回答。"""
    if settings.llm_mode != "deepseek":
        raise RuntimeError("真实模型未启用：请将 LLM_MODE 设置为 deepseek。")
    if not settings.deepseek_api_key.strip():
        raise RuntimeError("DEEPSEEK_API_KEY 未配置，无法执行真实 AI 分析。")
    return DeepSeekClient(
        api_key=settings.deepseek_api_key,
        base_url=settings.deepseek_base_url,
        model=settings.model_name,
    )


def get_llm_client():
    """按配置返回模型客户端；mock 模式保持选品 Agent 与测试离线可演示。"""
    if settings.llm_mode == "deepseek":
        return get_real_llm_client()
    return MockLLMClient()


__all__ = ["ChatMessage", "ToolCall", "DeepSeekClient", "MockLLMClient", "get_llm_client", "get_real_llm_client"]
