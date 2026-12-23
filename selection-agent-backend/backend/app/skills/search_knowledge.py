"""Skill: search_knowledge —— 选品知识库的离线 RAG 检索（支持口语化查询）。

选型：NAS/内网无 GPU、不能下载嵌入模型，因此使用 jieba 分词 + rank_bm25 的纯
Python 方案，零模型下载、离线可跑；再叠加一层口语化同义词扩展，把"会不会压货"
"能不能上"这类泛化问法映射到库存、毛利、试销等业务术语。
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from functools import lru_cache
from typing import Any

from pydantic import BaseModel, Field

from app import industry
from app.schemas import KnowledgeChunk, SkillResult
from app.skills.base import Skill, validate_input

try:  # pragma: no cover - 依赖存在时走主路径
    import jieba
    from rank_bm25 import BM25Okapi

    _HAS_JIEBA = True
except ImportError:  # pragma: no cover - 降级路径
    jieba = None
    BM25Okapi = None
    _HAS_JIEBA = False

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
LATIN_RE = re.compile(r"[a-zA-Z0-9]+")

# 口语化 → 业务术语，解决"压货/卖不动/能不能上"等零散问法的召回问题
QUERY_EXPANSIONS = {
    "压货": "库存 滞销 周转 起订量 moq",
    "压库存": "库存 滞销 周转 起订量",
    "卖不动": "库存 滞销 周转 试销",
    "囤货": "库存 滞销 起订量",
    "贵": "毛利 定价 成本",
    "赚不赚钱": "毛利 净利 回本 盈亏平衡",
    "利润": "毛利 净利 回本",
    "退货": "退货率 差评 尺码 色差",
    "差评": "退货率 差评 尺码 色差 起球",
    "降价": "价格战 竞品 低价 定价",
    "价格战": "价格战 竞品 低价 定价",
    "拼价格": "价格战 竞品 低价",
    "拖": "交期 供应商 打样",
    "工期": "交期 供应商 打样",
    "合规": "合规 GB18401 检测 纤维含量",
    "质检": "合规 GB18401 检测 纤维含量",
    "尺码": "尺码表 版型 退货率",
    "拍": "样衣 拍摄 详情页",
    "上架": "试销 拍摄 上架 详情页",
    "能不能上": "选品 试销 毛利 风险",
    "能不能卖": "选品 试销 毛利 风险",
    "值得": "选品 毛利 风险 试销",
    "裙子": "半身裙",
    "羽绒": "羽绒服",
    "针织": "针织开衫",
    "牛仔": "牛仔裤",
    "打底": "打底衫",
}


def tokenize(text: str) -> list[str]:
    if _HAS_JIEBA:
        return [t.strip().lower() for t in jieba.lcut(text) if t.strip()]
    # 降级分词：中文按字 bigram + 英文单词，保证无第三方库也能召回
    tokens = LATIN_RE.findall(text.lower())
    han = "".join(CJK_RE.findall(text))
    tokens.extend(han[i : i + 2] for i in range(len(han) - 1))
    tokens.extend(list(han))
    return tokens


def expand_query(query: str) -> str:
    """口语化扩展：命中口语词后拼接业务术语，提升 BM25 召回。"""
    extras: list[str] = []
    for colloquial, business in QUERY_EXPANSIONS.items():
        if colloquial in query and business not in extras:
            extras.append(business)
    return " ".join([query, *extras]) if extras else query


class _FallbackBM25:
    """依赖缺失时的轻量 BM25 实现，接口与 rank_bm25.BM25Okapi 对齐。"""

    def __init__(self, corpus: list[list[str]]) -> None:
        self.corpus = corpus
        self.doc_len = [len(doc) for doc in corpus]
        self.avgdl = max(sum(self.doc_len) / max(len(corpus), 1), 1)
        df: dict[str, int] = {}
        for doc in corpus:
            for term in set(doc):
                df[term] = df.get(term, 0) + 1
        self.idf = {
            term: math.log(1 + (len(corpus) - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }

    def get_scores(self, query: list[str]) -> list[float]:
        scores: list[float] = []
        for doc, dl in zip(self.corpus, self.doc_len):
            tf: dict[str, int] = {}
            for term in doc:
                tf[term] = tf.get(term, 0) + 1
            score = 0.0
            for term in query:
                if term in tf:
                    score += self.idf.get(term, 0.0) * (
                        tf[term] * 2.2 / (tf[term] + 1.2 * (0.25 + 0.75 * dl / self.avgdl))
                    )
            scores.append(round(score, 4))
        return scores


class SearchInput(BaseModel):
    query: str = Field(min_length=1)
    top_k: int = 3


class SearchKnowledgeSkill(Skill):
    name = "search_knowledge"
    description = (
        "检索选品 SOP、类目趋势与竞品情报知识库，支持口语化问题（如'这个裙子会不会压货'），"
        "返回最相关的规程、阈值和案例，供选品结论与风险建议做循证引用。"
    )
    input_schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "检索问题，例如 '这个裙子会不会压货'"},
            "top_k": {"type": "integer", "description": "返回条数，默认 3", "default": 3},
        },
        "required": ["query"],
    }

    def run(self, params: dict[str, Any], context: dict[str, Any] | None = None) -> SkillResult:
        inp, err = validate_input(SearchInput, params)
        if err:
            return err
        assert inp is not None
        query = inp.query.strip()
        top_k = max(1, int(inp.top_k or 3))
        expanded = expand_query(query)

        chunks = self._load_corpus(str(industry.knowledge_dir()))
        tokenized = [tokenize(chunk.text) for chunk in chunks]
        bm25 = BM25Okapi(tokenized) if _HAS_JIEBA else _FallbackBM25(tokenized)
        scores = bm25.get_scores(tokenize(expanded))

        ranked = sorted(zip(chunks, scores), key=lambda pair: pair[1], reverse=True)[:top_k]
        hits = [
            KnowledgeChunk(
                doc_id=chunk.doc_id,
                title=chunk.title,
                source=chunk.source,
                text=chunk.text,
                score=round(float(score), 4),
            ).model_dump()
            for chunk, score in ranked
            if score > 0
        ]
        data = {"chunks": hits, "expanded_query": expanded, "fallback_used": not _HAS_JIEBA}
        if not hits:
            return SkillResult(
                ok=True,
                data=data,
                warnings=["知识库无匹配内容，回答时应明确告知无依据而非编造"],
                fallback_used=not _HAS_JIEBA,
            )
        return SkillResult(ok=True, data=data, fallback_used=not _HAS_JIEBA)

    @staticmethod
    @lru_cache(maxsize=6)
    def _load_corpus(knowledge_dir: str) -> list[KnowledgeChunk]:
        knowledge_root = Path(knowledge_dir)
        chunks: list[KnowledgeChunk] = []

        # 1) 选品 SOP：按二级标题切块
        sop_path = knowledge_root / "selection_sop.md"
        if sop_path.exists():
            title = "选品 SOP"
            buffer: list[str] = []

            def flush() -> None:
                if buffer:
                    chunks.append(
                        KnowledgeChunk(
                            doc_id=f"sop-{len(chunks) + 1}",
                            title=title,
                            source="sop",
                            text="\n".join(buffer).strip(),
                        )
                    )
                    buffer.clear()

            for line in sop_path.read_text(encoding="utf-8").splitlines():
                if line.startswith("## "):
                    flush()
                    title = line[3:].strip()
                elif line.strip() and not line.startswith("# "):
                    buffer.append(line)
            flush()

        # 2) 类目趋势笔记 + 竞品情报：JSONL 一条一个 chunk
        for file_name, source in (
            ("category_trends.jsonl", "trend"),
            ("competitor_intel.jsonl", "competitor_intel"),
        ):
            path = knowledge_root / file_name
            if not path.exists():
                continue
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                record = json.loads(line)
                chunks.append(
                    KnowledgeChunk(
                        doc_id=record["doc_id"],
                        title=record["title"],
                        source=source,
                        text=(
                            f"{record['title']} 类目：{record.get('category', '')} "
                            f"{record.get('text', '')} 标签：{' '.join(record.get('tags', []))}"
                        ),
                    )
                )
        return chunks
