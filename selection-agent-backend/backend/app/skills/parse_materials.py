"""Skill: parse_materials —— 接收并解析零散选品资料包。

支持六类资料：竞品商品卡 TXT、评论摘录 CSV、价格表 CSV、供应商报价 CSV、
退货原因 CSV、类目趋势笔记 MD；账号导出常见的脏数据（缺列、重复主键、
空主键、非法数字）会被隔离到 dirty_rows，不阻断后续分析。

source=inline 用于用户直接粘贴的混合资料正文：这类文本没有固定结构，
由 LLM 抽取成 MaterialDigest 并过 Pydantic 校验；LLM 不可用时降级为规则解析。
"""

from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ValidationError, model_validator

from app import industry
from app.config import settings
from app.datasource.database import DATASET_TABLES, DatabaseSource, DatabaseSourceError
from app.llm.base import ChatMessage
from app.llm.deepseek import DeepSeekClient
from app.scenario import load_scenario
from app.schemas import (
    CompetitorCard,
    MaterialDigest,
    PriceRow,
    ReturnRow,
    ReviewSnippet,
    SkillResult,
    SupplierQuote,
    TrendNote,
)
from app.skills.base import Skill, validate_input

SUPPORTED_EXT = {".csv", ".txt", ".md", ".json", ".jsonl"}
OPTIONAL_EXT = {".xlsx", ".docx", ".pdf"}
MAX_INLINE_CHARS = 20000

HEADER_ALIASES = {
    "sku": "sku",
    "商品名称": "product_name",
    "产品名称": "product_name",
    "名称": "product_name",
    "类目": "category",
    "品类": "category",
    "吊牌价": "list_price",
    "原价": "list_price",
    "活动价": "promo_price",
    "券后价": "promo_price",
    "售价": "promo_price",
    "平台": "platform",
    "月销": "monthly_sales",
    "月销量": "monthly_sales",
    "评分": "rating",
    "供应商": "supplier",
    "成本价": "cost_price",
    "成本": "cost_price",
    "起订量": "moq",
    "moq": "moq",
    "交期天数": "lead_time_days",
    "交期": "lead_time_days",
    "尺码表": "size_chart",
    "规格表": "size_chart",
    "参数表": "size_chart",
    "合规报告": "compliance_report",
    "备案/检测报告": "compliance_report",
    "认证/检测报告": "compliance_report",
    "备案报告": "compliance_report",
    "打样天数": "sample_days",
    "销量": "sales_count",
    "退货数": "return_count",
    "主要退货原因": "main_reasons",
    "退货原因": "main_reasons",
    "评论id": "review_id",
    "评论ID": "review_id",
    "评论内容": "content",
    "内容": "content",
}

MATERIAL_REQUIRED = {
    "price_list": ["sku", "product_name", "list_price"],
    "supplier_quote": ["sku", "supplier", "cost_price", "moq", "lead_time_days"],
    "return_reason": ["sku", "sales_count", "return_count"],
    "review": ["review_id", "sku", "rating", "content"],
}

PRIMARY_KEY = {
    "price_list": "sku",
    "supplier_quote": "sku",
    "return_reason": "sku",
    "review": "review_id",
}

CARD_KEYS = {
    "SKU": "competitor_sku",
    "平台": "platform",
    "类目": "category",
    "标题": "title",
    "价格": "price",
    "券后价": "promo_price",
    "活动价": "promo_price",
    "月销": "monthly_sales",
    "评分": "rating",
    "卖点": "selling_points",
    "差评关键词": "negative_keywords",
}

NUM_RE = re.compile(r"\d+(?:\.\d+)?")

# --------------------------------------------------------- 粘贴资料 LLM 抽取
_STRING_ARRAY = {"type": "array", "items": {"type": "string"}}

INLINE_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "emit_material_digest",
        "description": "把用户粘贴的零散资料正文抽取成结构化资料摘要。",
        "parameters": {
            "type": "object",
            "properties": {
                "material_type": {
                    "type": "string",
                    "enum": [
                        "competitor_card",
                        "review",
                        "price_list",
                        "supplier_quote",
                        "return_reason",
                        "trend_note",
                        "generic",
                    ],
                    "description": "正文只含单一类型时填对应类型；混合多种资料时填 generic",
                },
                "prices": {
                    "type": "array",
                    "description": "我方在售 SKU 的价格记录",
                    "items": {
                        "type": "object",
                        "properties": {
                            "sku": {"type": "string"},
                            "product_name": {"type": "string"},
                            "category": {"type": "string"},
                            "list_price": {"type": "number"},
                            "promo_price": {"type": "number"},
                            "platform": {"type": "string"},
                            "monthly_sales": {"type": "integer"},
                            "rating": {"type": "number"},
                            "channel": {"type": "string", "description": "销售渠道，如 抖音直播/天猫/拼多多/档口"},
                            "target_audience": {"type": "string", "description": "目标人群，正文明确写了才填"},
                            "colors": {"type": "integer", "description": "颜色数"},
                            "sizes": {"type": "integer", "description": "尺码数"},
                            "commission_rate": {"type": "number", "description": "达人/推广佣金率，0.2 表示 20%"},
                        },
                        "required": ["sku", "product_name", "category", "list_price"],
                    },
                },
                "quotes": {
                    "type": "array",
                    "description": "供应商报价记录",
                    "items": {
                        "type": "object",
                        "properties": {
                            "sku": {"type": "string"},
                            "supplier": {"type": "string"},
                            "cost_price": {"type": "number"},
                            "moq": {"type": "integer"},
                            "lead_time_days": {"type": "integer"},
                            "size_chart": {"type": "boolean"},
                            "compliance_report": {"type": "string"},
                            "sample_days": {"type": "integer"},
                            "colors": {"type": "integer", "description": "颜色数"},
                            "sizes": {"type": "integer", "description": "尺码数"},
                        },
                        "required": ["sku", "supplier"],
                    },
                },
                "returns": {
                    "type": "array",
                    "description": "退货统计记录",
                    "items": {
                        "type": "object",
                        "properties": {
                            "sku": {"type": "string"},
                            "sales_count": {"type": "integer"},
                            "return_count": {"type": "integer"},
                            "reasons": _STRING_ARRAY,
                        },
                        "required": ["sku"],
                    },
                },
                "reviews": {
                    "type": "array",
                    "description": "评论摘录",
                    "items": {
                        "type": "object",
                        "properties": {
                            "review_id": {"type": "string"},
                            "sku": {"type": "string"},
                            "rating": {"type": "integer"},
                            "platform": {"type": "string"},
                            "content": {"type": "string"},
                        },
                        "required": ["sku", "content"],
                    },
                },
                "competitor_cards": {
                    "type": "array",
                    "description": "竞品商品卡",
                    "items": {
                        "type": "object",
                        "properties": {
                            "competitor_sku": {"type": "string"},
                            "platform": {"type": "string"},
                            "category": {"type": "string"},
                            "title": {"type": "string"},
                            "price": {"type": "number"},
                            "promo_price": {"type": "number"},
                            "monthly_sales": {"type": "integer"},
                            "rating": {"type": "number"},
                            "selling_points": _STRING_ARRAY,
                            "negative_keywords": _STRING_ARRAY,
                        },
                        "required": ["competitor_sku", "category"],
                    },
                },
                "trends": {
                    "type": "array",
                    "description": "类目趋势笔记",
                    "items": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string"},
                            "category": {"type": "string"},
                            "text": {"type": "string"},
                            "tags": _STRING_ARRAY,
                        },
                        "required": ["title"],
                    },
                },
                "missing": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "正文里明确缺失、无法抽取的字段说明",
                },
                "attributes": {
                    "type": "object",
                    "description": "整份资料通用的选品维度；行级没有时用它兜底。正文没写就留空对象，不要推测。",
                    "properties": {
                        "channel": {"type": "string"},
                        "target_audience": {"type": "string"},
                        "colors": {"type": "integer"},
                        "sizes": {"type": "integer"},
                        "commission_rate": {"type": "number"},
                    },
                },
                "warnings": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "口径冲突、疑似脏数据等需要人工留意的问题",
                },
                "confidence": {
                    "type": "number",
                    "description": "0 到 1 之间，表示你对本次抽取准确度的判断",
                },
            },
            "required": [
                "material_type",
                "prices",
                "quotes",
                "returns",
                "reviews",
                "competitor_cards",
                "trends",
                "missing",
                "attributes",
                "warnings",
                "confidence",
            ],
        },
    },
}

INLINE_SYSTEM_PROMPT = """你是电商商品选品资料解析器。用户粘贴了一段零散资料，可能混着竞品商品卡、评论摘录、
供应商报价、退货统计、趋势笔记和群聊噪声。

必须调用 emit_material_digest 返回结构化结果，不要直接输出正文。

规则：
1. 只抽取正文里明确出现的信息，禁止推测、禁止用行业均值补全缺失字段；
2. 数字一律用阿拉伯数字，价格与成本不带货币符号，百分比换算成实际数值；
3. 判断「我方 SKU」还是「竞品」，只看 SKU 编号是否与供应商报价、退货统计重合：
   只要某个 SKU 在供应商报价或退货统计里出现过，它就是我方 SKU，必须把它的售价写进 prices
   （list_price 与 promo_price 都填该售价），不得因为段落标题写着「竞品」「渠道」而放弃；
   标题与编号冲突时按编号判定，并把冲突写进 warnings；
   只出现在商品卡、且与供应商报价/退货统计毫无重合的，才是竞品，写进 competitor_cards；
4. 评论没有 review_id 时留空，由系统按顺序补编号；
   评分只填正文给出的数字，正文没给就不要编造；
   但如果该段标题明确写着「差评」「负评」「中差评」，rating 填 1，
   并在 warnings 里注明「该段标注为差评但未给评分，已按 1 分处理」；标题没标倾向时 rating 留空；
5. 群聊寒暄、表情、无关噪声直接忽略；但群聊里提到的口径冲突（如「成本不含税」）要写进 warnings；
6. 正文缺某类资料时对应数组留空，并把缺什么写进 missing；
7. material_type：正文只含单一类型时填对应类型，混合多种资料时填 generic；
8. 渠道、目标人群、颜色数、尺码数、佣金率只在正文明确写了才填，写进对应行或 attributes；
   正文没写就留空并在 missing 里说明，禁止按常识补全（例如不要因为是连衣裙就填「25-35 岁女性」）；
9. confidence 用 0 到 1 之间的数字。"""


def _inline_llm_ready() -> bool:
    return settings.llm_mode == "deepseek" and bool(settings.deepseek_api_key)


class ParseInput(BaseModel):
    source: Literal["file", "database", "inline"] = "file"
    file_name: str = ""
    dataset: str = ""
    material_type: str = "auto"
    text: str = ""

    @model_validator(mode="after")
    def _check_source(self) -> "ParseInput":
        if self.source == "file" and not self.file_name:
            raise ValueError("source=file 时必须提供 file_name")
        if self.source == "database" and self.dataset not in DATASET_TABLES:
            raise ValueError(f"source=database 时 dataset 必须是：{', '.join(DATASET_TABLES)}")
        return self


class ParseMaterialsSkill(Skill):
    name = "parse_materials"
    description = (
        "接收零散业务资料包并解析：竞品商品卡 TXT、评论摘录 CSV、价格表 CSV、"
        "供应商报价 CSV、退货原因 CSV、类目趋势笔记 MD；也支持从只读数据库按数据集读取，"
        "以及解析用户直接粘贴的混合资料正文（source=inline）。"
        "返回结构化记录、缺失字段、脏数据行与解析置信度，供后续信息提取使用。"
    )
    input_schema = {
        "type": "object",
        "properties": {
            "source": {
                "type": "string",
                "enum": ["file", "database", "inline"],
                "description": "资料来自上传/样本文件、只读数据库，还是用户粘贴的正文",
            },
            "file_name": {
                "type": "string",
                "description": "source=file 时的资料文件名，位于后端 data/samples 或上传目录",
            },
            "dataset": {
                "type": "string",
                "enum": list(DATASET_TABLES),
                "description": "source=database 时的数据集名称",
            },
            "text": {
                "type": "string",
                "description": "source=inline 时的资料正文；不填则使用本次会话里用户粘贴的正文",
            },
            "material_type": {
                "type": "string",
                "enum": [
                    "auto",
                    "competitor_card",
                    "review",
                    "price_list",
                    "supplier_quote",
                    "return_reason",
                    "trend_note",
                    "generic",
                ],
                "description": "文件资料类型，auto 时按文件名与表头自动识别",
            },
        },
        "required": ["source"],
    }

    def run(self, params: dict[str, Any], context: dict[str, Any] | None = None) -> SkillResult:
        inp, err = validate_input(ParseInput, params)
        if err:
            return err
        assert inp is not None

        if inp.source == "inline":
            return self._run_inline(inp, context or {})

        if inp.source == "database":
            try:
                digest = DatabaseSource().load(inp.dataset)
            except DatabaseSourceError as exc:
                return SkillResult(
                    ok=False,
                    error=str(exc),
                    error_type="database_error",
                    warnings=["数据库接入失败，请检查 DATABASE_URL 或先播种演示库"],
                )
            return SkillResult(ok=True, data=digest.model_dump(), warnings=digest.warnings)

        # 只接受资料包根目录下的文件名：带路径成分的名字可能指向 .trash 等子目录
        if Path(inp.file_name).name != inp.file_name or not inp.file_name:
            return SkillResult(ok=False, error="非法路径访问被拒绝", error_type="parse_error")
        sample_dir = industry.sample_dir()
        path = (sample_dir / inp.file_name).resolve()
        if not str(path).startswith(str(sample_dir.resolve())):
            return SkillResult(ok=False, error="非法路径访问被拒绝", error_type="parse_error")
        if not path.exists():
            return SkillResult(ok=False, error=f"文件不存在：{inp.file_name}", error_type="parse_error")

        ext = path.suffix.lower()
        if ext in OPTIONAL_EXT:
            return SkillResult(
                ok=False,
                error=f"{ext} 解析依赖未安装或当前环境不可用",
                error_type="dependency_missing",
                warnings=[f"请安装对应依赖后重试：{inp.file_name}"],
            )
        if ext not in SUPPORTED_EXT:
            return SkillResult(
                ok=False,
                error=f"不支持的文件格式：{ext}",
                error_type="unsupported_file",
                warnings=[f"文件 {inp.file_name} 已跳过，其余资料继续处理"],
            )

        if ext == ".csv":
            digest = self._parse_csv(path, inp.file_name, inp.material_type)
        elif ext == ".txt":
            digest = self._parse_txt(path, inp.file_name, inp.material_type)
        elif ext == ".md":
            digest = self._parse_markdown(path, inp.file_name)
        else:
            digest = self._parse_generic_json(path, inp.file_name)

        return SkillResult(ok=True, data=digest.model_dump(), warnings=digest.warnings)

    # ---------------------------------------------------------------- INLINE
    def _run_inline(self, inp: ParseInput, context: dict[str, Any]) -> SkillResult:
        """用户粘贴的混合资料：优先 LLM 抽取，失败降级规则解析。"""
        text = (inp.text or str(context.get("raw_text") or "")).strip()
        if not text:
            return SkillResult(
                ok=False,
                error="source=inline 时必须提供资料正文（text 参数或会话 raw_text）",
                error_type="validation_error",
            )
        text = text[:MAX_INLINE_CHARS]

        digest = self._extract_with_llm(text)
        if digest is not None:
            return SkillResult(ok=True, data=digest.model_dump(), warnings=digest.warnings)

        digest = self._parse_inline_rules(text)
        digest.warnings.insert(0, "LLM 抽取不可用，已降级为规则解析，字段可能不完整")
        return SkillResult(
            ok=True, data=digest.model_dump(), warnings=digest.warnings, fallback_used=True
        )

    def _extract_with_llm(self, text: str) -> MaterialDigest | None:
        if not _inline_llm_ready():
            return None
        try:
            client = DeepSeekClient(
                api_key=settings.deepseek_api_key,
                base_url=settings.deepseek_base_url,
                model=settings.model_name,
            )
            reply = client.chat(
                [
                    ChatMessage(role="system", content=INLINE_SYSTEM_PROMPT),
                    ChatMessage(role="user", content=f"资料正文：\n{text}"),
                ],
                [INLINE_TOOL],
            )
        except Exception:
            return None

        for call in reply.tool_calls:
            if call.name != "emit_material_digest" or call.arguments.get("_parse_error"):
                continue
            return self._to_digest(call.arguments)
        return None

    def _to_digest(self, raw: dict[str, Any]) -> MaterialDigest | None:
        """把模型返回补齐成合法 MaterialDigest；结构不合法一律丢弃。"""
        payload = dict(raw)
        payload["file_id"] = "pasted"
        payload["file_name"] = "粘贴资料"
        payload["source"] = "inline"
        if not isinstance(payload.get("attributes"), dict):
            payload["attributes"] = {}

        for index, review in enumerate(payload.get("reviews") or [], start=1):
            if isinstance(review, dict) and not str(review.get("review_id") or "").strip():
                review["review_id"] = f"REV-{index:03d}"
        for row in payload.get("returns") or []:
            if not isinstance(row, dict) or row.get("return_rate") is not None:
                continue
            sales, returns = row.get("sales_count"), row.get("return_count")
            if sales and returns is not None:
                row["return_rate"] = round(returns / sales, 4)

        try:
            digest = MaterialDigest.model_validate(payload)
        except ValidationError:
            return None

        digest.record_count = self._total_records(digest)
        digest.confidence = round(min(max(float(digest.confidence or 0.0), 0.0), 1.0), 2)
        return digest

    def _parse_inline_rules(self, text: str) -> MaterialDigest:
        """LLM 不可用时的兜底：按 === 分段，CSV 段走表头识别，商品卡段按竞品卡处理。"""
        digest = MaterialDigest(
            file_id="pasted", file_name="粘贴资料", source="inline", material_type="generic"
        )
        for block in re.split(r"^===.*===\s*$", text, flags=re.MULTILINE):
            block = block.strip()
            if not block:
                continue
            lines = [line for line in block.splitlines() if line.strip()]
            if not lines:
                continue
            head = lines[0].lower()
            if "," in head and "sku" in head:
                self._absorb_csv(digest, block)
            elif "【" in block and ("售价" in block or "卖点" in block):
                self._absorb_cards(digest, block)

        digest.record_count = self._total_records(digest)
        digest.confidence = 0.4 if digest.record_count else 0.1
        if not digest.record_count:
            digest.warnings.append("规则解析未识别到结构化记录，请检查资料格式或启用 LLM 抽取")
        return digest

    def _absorb_csv(self, digest: MaterialDigest, block: str) -> None:
        reader = csv.DictReader(io.StringIO(block))
        raw_headers = reader.fieldnames or []
        headers = [HEADER_ALIASES.get(h.strip(), h.strip().lower()) for h in raw_headers]
        resolved = self._resolve_type("", headers, "auto")
        for row in reader:
            mapped = {headers[i]: self._clean(v) for i, v in enumerate(row.values()) if i < len(headers)}
            try:
                record = self._to_record(resolved, mapped)
            except KeyError as exc:
                digest.dirty_rows.append({"reason": f"缺少必备字段：{exc}", "raw": mapped})
                continue
            if isinstance(record, str):
                digest.dirty_rows.append({"reason": record, "raw": mapped})
                continue
            if record is not None:
                self._append_record(digest, resolved, record)

    def _absorb_cards(self, digest: MaterialDigest, block: str) -> None:
        for chunk in re.split(r"(?=【)", block):
            chunk = chunk.strip()
            if not chunk.startswith("【"):
                continue
            title = re.match(r"【(.+?)】", chunk)
            if not title:
                continue
            fields: dict[str, str] = {}
            for line in chunk.splitlines()[1:]:
                if ":" not in line and "：" not in line:
                    continue
                key, value = re.split(r"[：:]", line, maxsplit=1)
                fields[key.strip().lower()] = value.strip()
            sku = re.search(r"(S-[A-Z]+-\d+|[A-Z]{2,}-[A-Z0-9-]+)", title.group(1))
            if not sku:
                digest.dirty_rows.append({"reason": "商品卡缺少 SKU", "raw": chunk[:120]})
                continue
            digest.competitor_cards.append(
                CompetitorCard(
                    competitor_sku=sku.group(1),
                    platform=fields.get("渠道", ""),
                    category=title.group(1).replace(sku.group(1), "").strip(),
                    title=title.group(1),
                    price=self._first_number(fields.get("售价", "")),
                    monthly_sales=self._int(fields.get("月销"), required=False)[0],
                    rating=self._number(fields.get("评分"), required=False)[0],
                    selling_points=self._split(fields.get("卖点", "")),
                )
            )

    @staticmethod
    def _total_records(digest: MaterialDigest) -> int:
        return (
            len(digest.prices)
            + len(digest.quotes)
            + len(digest.returns)
            + len(digest.reviews)
            + len(digest.competitor_cards)
            + len(digest.trends)
        )

    # ------------------------------------------------------------------ CSV
    def _parse_csv(self, path: Path, file_name: str, material_type: str) -> MaterialDigest:
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            raw_headers = reader.fieldnames or []
            headers = [HEADER_ALIASES.get(h.strip(), h.strip().lower()) for h in raw_headers]
            rows = [
                {headers[i]: self._clean(v) for i, v in enumerate(row.values()) if i < len(headers)}
                for row in reader
            ]

        resolved = self._resolve_type(file_name, headers, material_type)
        warnings: list[str] = []
        missing: list[str] = []
        dirty: list[dict[str, Any]] = []

        required = MATERIAL_REQUIRED.get(resolved, [])
        for col in required:
            if col not in headers:
                missing.append(col)
        if missing:
            warnings.append(f"缺少必备列：{', '.join(missing)}，相关字段将进入数据缺口")

        digest = MaterialDigest(
            file_id=path.stem,
            file_name=file_name,
            material_type=resolved,
            missing=missing,
            dirty_rows=dirty,
            warnings=warnings,
        )

        primary = PRIMARY_KEY.get(resolved, headers[0] if headers else "id")
        seen: set[str] = set()
        for idx, row in enumerate(rows, start=2):
            row_id = row.get(primary, "")
            if not row_id:
                dirty.append({"row": idx, "reason": f"主键 {primary} 为空", "raw": row})
                continue
            if resolved in PRIMARY_KEY:
                if row_id in seen:
                    dirty.append({"row": idx, "reason": f"重复主键 {row_id}", "raw": row})
                    warnings.append(f"第 {idx} 行主键 {row_id} 重复，已去重")
                    continue
                seen.add(row_id)

            empty_required = [c for c in required if c in headers and not row.get(c)]
            if empty_required:
                dirty.append({"row": idx, "reason": f"必填字段为空：{', '.join(empty_required)}", "raw": row})
                continue

            record = self._to_record(resolved, row)
            if isinstance(record, str):  # 数字非法等确定性错误
                dirty.append({"row": idx, "reason": record, "raw": row})
                continue
            if record is not None:
                self._append_record(digest, resolved, record)

        digest.record_count = self._count_records(digest, resolved) or len(rows)
        digest.dirty_rows = dirty
        digest.warnings = warnings
        digest.confidence = round(self._confidence(rows, dirty, headers), 2)
        return digest

    def _to_record(self, resolved: str, row: dict[str, str]) -> Any:
        if resolved == "price_list":
            list_price, error = self._number(row.get("list_price"))
            if error:
                return f"吊牌价非法：{row.get('list_price')}"
            promo, error = self._number(row.get("promo_price"), required=False)
            if error:
                return f"活动价非法：{row.get('promo_price')}"
            monthly, _ = self._int(row.get("monthly_sales"))
            rating, _ = self._number(row.get("rating"), required=False)
            colors, _ = self._int(row.get("colors"), required=False)
            sizes, _ = self._int(row.get("sizes"), required=False)
            commission, _ = self._number(row.get("commission_rate"), required=False)
            return PriceRow(
                sku=row["sku"],
                product_name=row.get("product_name", ""),
                category=row.get("category", ""),
                list_price=list_price,
                promo_price=promo,
                platform=row.get("platform", ""),
                monthly_sales=monthly,
                rating=rating,
                channel=row.get("channel", ""),
                target_audience=row.get("target_audience", ""),
                colors=colors,
                sizes=sizes,
                commission_rate=commission,
            )
        if resolved == "review":
            rating, error = self._int(row.get("rating"))
            if error:
                return f"评分非法：{row.get('rating')}"
            return ReviewSnippet(
                review_id=row["review_id"],
                sku=row.get("sku", ""),
                rating=rating,
                platform=row.get("platform", ""),
                content=row.get("content", ""),
            )
        if resolved == "supplier_quote":
            cost, error = self._number(row.get("cost_price"), required=False)
            if error:
                return f"成本价非法：{row.get('cost_price')}"
            moq, _ = self._int(row.get("moq"))
            lead, _ = self._int(row.get("lead_time_days"))
            sample, _ = self._int(row.get("sample_days"))
            colors, _ = self._int(row.get("colors"), required=False)
            sizes, _ = self._int(row.get("sizes"), required=False)
            return SupplierQuote(
                sku=row["sku"],
                supplier=row.get("supplier", ""),
                cost_price=cost,
                moq=moq,
                lead_time_days=lead,
                size_chart=self._bool_cn(row.get("size_chart")),
                compliance_report=row.get("compliance_report", ""),
                sample_days=sample,
                colors=colors,
                sizes=sizes,
            )
        if resolved == "return_reason":
            sales, error = self._int(row.get("sales_count"))
            if error:
                return f"销量非法：{row.get('sales_count')}"
            returns, error = self._int(row.get("return_count"))
            if error:
                return f"退货数非法：{row.get('return_count')}"
            rate = round(returns / sales, 4) if sales else None
            return ReturnRow(
                sku=row["sku"],
                sales_count=sales,
                return_count=returns,
                return_rate=rate,
                reasons=self._split(row.get("main_reasons", "")),
            )
        return None

    @staticmethod
    def _append_record(digest: MaterialDigest, resolved: str, record: Any) -> None:
        mapping = {
            "price_list": "prices",
            "review": "reviews",
            "supplier_quote": "quotes",
            "return_reason": "returns",
        }
        field = mapping.get(resolved)
        if field:
            getattr(digest, field).append(record)

    @staticmethod
    def _count_records(digest: MaterialDigest, resolved: str) -> int:
        mapping = {
            "price_list": digest.prices,
            "review": digest.reviews,
            "supplier_quote": digest.quotes,
            "return_reason": digest.returns,
        }
        records = mapping.get(resolved, [])
        return len(records)

    # ------------------------------------------------------------------ TXT
    def _parse_txt(self, path: Path, file_name: str, material_type: str) -> MaterialDigest:
        text = path.read_text(encoding="utf-8")
        resolved = material_type if material_type != "auto" else self._resolve_type(file_name, [], "auto")
        if resolved == "competitor_card" or "【竞品商品卡】" in text:
            return self._parse_cards(path, file_name, text)
        lines = [line for line in text.splitlines() if line.strip()]
        return MaterialDigest(
            file_id=path.stem,
            file_name=file_name,
            material_type=resolved if resolved != "auto" else "generic",
            record_count=len(lines),
            warnings=[] if lines else ["文本为空或格式无法识别"],
            confidence=0.6 if lines else 0.2,
        )

    def _parse_cards(self, path: Path, file_name: str, text: str) -> MaterialDigest:
        blocks = re.split(r"【竞品商品卡】", text)
        cards: list[CompetitorCard] = []
        dirty: list[dict[str, Any]] = []
        for idx, block in enumerate(blocks, start=1):
            block = block.strip()
            if not block or ("SKU" not in block and "sku" not in block):
                continue
            fields: dict[str, str] = {}
            for line in block.splitlines():
                if "：" not in line and ":" not in line:
                    continue
                key, value = re.split(r"[：:]", line, maxsplit=1)
                canonical = CARD_KEYS.get(key.strip(), key.strip().lower())
                fields[canonical] = value.strip()
            sku = fields.get("competitor_sku", "")
            if not sku:
                dirty.append({"row": idx, "reason": "竞品卡缺少 SKU", "raw": block[:120]})
                continue
            price = self._first_number(fields.get("price", ""))
            promo = self._first_number(fields.get("promo_price", ""))
            cards.append(
                CompetitorCard(
                    competitor_sku=sku,
                    platform=fields.get("platform", ""),
                    category=fields.get("category", ""),
                    title=fields.get("title", ""),
                    price=price,
                    promo_price=promo,
                    monthly_sales=self._int(fields.get("monthly_sales"))[0],
                    rating=self._number(fields.get("rating"), required=False)[0],
                    selling_points=self._split(fields.get("selling_points", "")),
                    negative_keywords=self._split(fields.get("negative_keywords", "")),
                )
            )

        warnings = [] if cards else ["未识别到竞品商品卡，请检查【竞品商品卡】标记或 SKU 字段"]
        return MaterialDigest(
            file_id=path.stem,
            file_name=file_name,
            material_type="competitor_card",
            record_count=len(cards),
            competitor_cards=cards,
            dirty_rows=dirty,
            warnings=warnings,
            confidence=1.0 if cards else 0.2,
        )

    # ------------------------------------------------------------- MARKDOWN
    def _parse_markdown(self, path: Path, file_name: str) -> MaterialDigest:
        sections: list[TrendNote] = []
        title, buffer = "", []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("## "):
                if title:
                    sections.append(
                        TrendNote(title=title, category=title, text="\n".join(buffer).strip())
                    )
                title, buffer = line[3:].strip(), []
            elif line.strip() and not line.startswith("# "):
                buffer.append(line)
        if title:
            sections.append(TrendNote(title=title, category=title, text="\n".join(buffer).strip()))

        warnings = [] if sections else ["趋势笔记未识别到二级标题章节"]
        return MaterialDigest(
            file_id=path.stem,
            file_name=file_name,
            material_type="trend_note",
            record_count=len(sections),
            trends=sections,
            warnings=warnings,
            confidence=1.0 if sections else 0.3,
        )

    def _parse_generic_json(self, path: Path, file_name: str) -> MaterialDigest:
        text = path.read_text(encoding="utf-8")
        if path.suffix.lower() == ".jsonl":
            count = len([line for line in text.splitlines() if line.strip()])
        else:
            raw = json.loads(text)
            count = len(raw) if isinstance(raw, list) else 1
        return MaterialDigest(
            file_id=path.stem,
            file_name=file_name,
            material_type="generic",
            record_count=count,
        )

    # ---------------------------------------------------------------- helpers
    @staticmethod
    def _resolve_type(file_name: str, headers: list[str], material_type: str) -> str:
        if material_type and material_type != "auto":
            return material_type
        name = file_name.lower()
        for spec in load_scenario().materials:
            if any(keyword.lower() in name for keyword in spec.keywords):
                return spec.type
        header_set = set(headers)
        if {"review_id"} <= header_set:
            return "review"
        if {"cost_price", "moq"} & header_set:
            return "supplier_quote"
        if {"sales_count", "return_count"} <= header_set:
            return "return_reason"
        if "list_price" in header_set or {"sku", "product_name"} <= header_set:
            return "price_list"
        return "generic"

    @staticmethod
    def _confidence(rows: list[dict[str, str]], dirty: list[dict[str, Any]], headers: list[str]) -> float:
        if not rows:
            return 0.0
        row_score = 1 - len(dirty) / len(rows)
        total_cells = max(len(rows) * len(headers), 1)
        filled = sum(1 for row in rows for value in row.values() if value)
        cell_score = filled / total_cells
        return max(0.1, row_score * 0.6 + cell_score * 0.4)

    @staticmethod
    def _clean(value: Any) -> str:
        return "" if value is None else str(value).strip()

    @staticmethod
    def _number(value: Any, required: bool = True) -> tuple[float | None, str | None]:
        if value is None or value == "":
            return None, ("数值不能为空" if required else None)
        try:
            return float(str(value).replace("¥", "").replace("元", "").strip()), None
        except ValueError:
            return None, "不是合法数字"

    @classmethod
    def _int(cls, value: Any, required: bool = True) -> tuple[int | None, str | None]:
        number, error = cls._number(value, required)
        if number is None:
            return None, error
        return int(number), None

    @staticmethod
    def _first_number(value: str) -> float | None:
        match = NUM_RE.search(value or "")
        return float(match.group()) if match else None

    @staticmethod
    def _bool_cn(value: Any) -> bool | None:
        text = str(value or "").strip().lower()
        if text in {"有", "是", "true", "yes", "y", "1"}:
            return True
        if text in {"无", "否", "false", "no", "n", "0"}:
            return False
        return None

    @staticmethod
    def _split(value: str) -> list[str]:
        return [item.strip() for item in re.split(r"[;；、|/]", value or "") if item.strip()]
