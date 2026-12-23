"""声明式业务场景配置：把选品决策工作流从代码中抽离为可配置的 JSON。

面试/交付要点：
- 业务方调整资料类型、技能编排、财务假设、报告章节、待办模板时只改 scenario.json；
- 代码只负责执行，不在提示词里硬编码业务阈值，避免"换类目就要改代码"。
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from app import industry
from app.config import CHANNEL_FILE


class MaterialSpec(BaseModel):
    type: str
    label: str
    keywords: list[str] = Field(default_factory=list)
    required: bool = False


class SkillSpec(BaseModel):
    name: str
    role: str
    stage: int = 1


class FinanceAssumptions(BaseModel):
    platform_fee_rate: float = 0.05
    fulfillment_cost: float = 12.0
    return_handling_cost: float = 15.0
    fixed_launch_cost: float = 3000.0
    min_gross_margin: float = 0.30
    target_gross_margin: float = 0.45
    target_net_margin: float = 0.15
    max_inventory_days: int = 90
    medium_inventory_days: int = 60
    default_return_rate: float = 0.10
    default_monthly_sales: int = 100
    default_commission_rate: float = 0.0
    max_return_rate: float = 0.9


class TodoTemplate(BaseModel):
    id: str
    title: str
    trigger: str
    owner: str
    priority: str = "P1"
    due_days: int = 3
    mode: str = "assist"


class ScenarioMultiplier(BaseModel):
    """敏感性档位：相对中性档的退货率、月销与佣金偏移。"""

    return_rate_multiplier: float = 1.0
    sales_multiplier: float = 1.0
    commission_delta: float = 0.0


class ChannelBenchmark(BaseModel):
    """单个渠道的经验基准。数值由业务方校准，不是平台官方口径。"""

    key: str
    label: str
    price_band: list[float] = Field(default_factory=list)
    platform_fee_rate: float = 0.05
    commission_rate: float = 0.0
    return_rate_assumption: float = 0.1
    trial_days: int = 7
    sell_through_pass: float = 0.1
    sell_through_reject: float = 0.06
    first_order_units: list[int] = Field(default_factory=list)
    content_requirements: str = ""
    note: str = ""


class ChannelBenchmarks(BaseModel):
    version: str = ""
    description: str = ""
    disclaimer: str = ""
    default_channel: str = "tmall"
    channels: dict[str, ChannelBenchmark] = Field(default_factory=dict)

    def get(self, key: str) -> ChannelBenchmark | None:
        """精确匹配渠道标识；未识别返回 None，不静默回落。"""
        return self.channels.get(key)

    def resolve(self, key: str) -> ChannelBenchmark | None:
        """按渠道标识取基准；未知标识回落到默认渠道。

        只用于「明确需要兜底」的场合。涉及金额与阈值的调用方应先用 get() 精确匹配，
        否则会把未识别渠道静默当成默认渠道，产出看似有依据实则失真的数字。
        """
        return self.channels.get(key) or self.channels.get(self.default_channel)


class Scenario(BaseModel):
    name: str
    version: str = ""
    positioning: str = ""
    materials: list[MaterialSpec] = Field(default_factory=list)
    data_sources: dict[str, Any] = Field(default_factory=dict)
    skills: list[SkillSpec] = Field(default_factory=list)
    finance: FinanceAssumptions = Field(default_factory=FinanceAssumptions)
    scenarios: dict[str, ScenarioMultiplier] = Field(default_factory=dict)
    report_sections: list[str] = Field(default_factory=list)
    todo_templates: list[TodoTemplate] = Field(default_factory=list)

    def material_label(self, material_type: str) -> str:
        for spec in self.materials:
            if spec.type == material_type:
                return spec.label
        return "通用资料"


@lru_cache(maxsize=8)
def _load_scenario_file(path: str, mtime_ns: int) -> Scenario:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return Scenario.model_validate(raw)


def load_scenario(pack_id: str | None = None) -> Scenario:
    path = industry.pack_path(pack_id, "scenario", "app/scenario.json")
    return _load_scenario_file(str(path), path.stat().st_mtime_ns)


@lru_cache(maxsize=1)
def load_channel_benchmarks() -> ChannelBenchmarks:
    raw = json.loads(CHANNEL_FILE.read_text(encoding="utf-8"))
    channels = {key: ChannelBenchmark(key=key, **value) for key, value in raw.get("channels", {}).items()}
    return ChannelBenchmarks(
        version=raw.get("version", ""),
        description=raw.get("description", ""),
        disclaimer=raw.get("disclaimer", ""),
        default_channel=raw.get("default_channel", "tmall"),
        channels=channels,
    )
