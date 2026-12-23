"""RAG 检索：口语化查询扩展、知识召回、无命中提示。"""

from app.skills.search_knowledge import SearchKnowledgeSkill, expand_query

skill = SearchKnowledgeSkill()


def test_colloquial_query_expands_to_business_terms():
    expanded = expand_query("这个裙子会不会压货")
    assert "库存" in expanded and "滞销" in expanded


def test_colloquial_query_hits_inventory_sop():
    result = skill.safe_run({"query": "这个半身裙会不会压货", "top_k": 3})
    assert result.ok
    assert result.data["chunks"]
    text = " ".join(chunk["text"] for chunk in result.data["chunks"])
    assert "库存" in text or "周转" in text
    assert result.data["expanded_query"] != "这个半身裙会不会压货"


def test_price_war_query_hits_competitor_intel():
    result = skill.safe_run({"query": "半身裙打价格战怎么办", "top_k": 3})
    assert result.ok
    assert any(chunk["source"] in {"competitor_intel", "sop"} for chunk in result.data["chunks"])


def test_empty_hit_returns_warning():
    result = skill.safe_run({"query": "量子纠缠星际旅行量子计算"})
    assert result.ok
    assert result.data["chunks"] == []
    assert result.warnings


def test_blank_query_fails_validation():
    result = skill.safe_run({"query": ""})
    assert not result.ok
    assert result.error_type == "validation_error"
