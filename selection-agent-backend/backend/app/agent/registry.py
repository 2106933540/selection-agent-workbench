"""Skill 注册表：对 LLM 暴露 OpenAI 工具 schema，对循环提供分发与产物归集。"""

from __future__ import annotations

from typing import Any

from app.schemas import SkillResult
from app.skills import build_default_skills


class SkillRegistry:
    def __init__(self) -> None:
        self._skills = build_default_skills()

    def tool_schemas(self) -> list[dict[str, Any]]:
        """OpenAI function-calling 规格的工具清单。"""
        return [
            {
                "type": "function",
                "function": {
                    "name": skill.name,
                    "description": skill.description,
                    "parameters": skill.input_schema,
                },
            }
            for skill in self._skills.values()
        ]

    def names(self) -> list[str]:
        return list(self._skills)

    def dispatch(
        self,
        name: str,
        arguments: dict[str, Any],
        context: dict[str, Any] | None = None,
    ) -> SkillResult:
        skill = self._skills.get(name)
        if skill is None:
            return SkillResult(ok=False, error=f"未知工具：{name}", error_type="unknown_tool")
        if arguments.get("_parse_error"):
            return SkillResult(
                ok=False,
                error=f"工具参数 JSON 解析失败：{arguments.get('_raw', '')}",
                error_type="invalid_arguments",
            )
        return skill.safe_run(arguments, context or {}, retry=1)

    @staticmethod
    def summarize(name: str, result: SkillResult) -> str:
        """给前端轨迹面板的一句话摘要。"""
        if not result.ok:
            return f"失败：{result.error}"
        data = result.data
        if name == "parse_materials":
            source_label = "数据库" if data.get("source") == "database" else "文件"
            return (
                f"解析{source_label} {data.get('file_name')}（{data.get('material_type')}）："
                f"{data.get('record_count', 0)} 条，脏数据 {len(data.get('dirty_rows', []))} 行，"
                f"置信度 {data.get('confidence')}"
            )
        if name == "extract_product_info":
            gaps = data.get("gaps", [])
            return f"提取 {len(data.get('products', []))} 个 SKU，数据缺口 {len(gaps)} 项"
        if name == "finance_calc":
            summary = data.get("summary", {})
            return (
                f"测算 {summary.get('sku_count', 0)} 个 SKU：主推 {summary.get('recommended', 0)} / "
                f"试销 {summary.get('trial', 0)} / 暂缓 {summary.get('rejected', 0)}"
            )
        if name == "assess_risk":
            return f"命中 {data.get('total', 0)} 条选品风险"
        if name == "search_knowledge":
            return f"召回 {len(data.get('chunks', []))} 条知识" + ("（已降级分词）" if data.get("fallback_used") else "")
        if name == "build_report":
            return f"生成选品报告与 {len(data.get('todos', []))} 条待办"
        return "执行完成"
