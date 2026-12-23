"""FastAPI 接口：健康检查、场景配置、资料列表、RAG 检索、SSE 全流程、会话回放。"""

from fastapi.testclient import TestClient

from app.main import app
from app.scripts.seed_demo_db import ensure_demo_db

ensure_demo_db()
client = TestClient(app)


def test_health_scenario_and_samples():
    health = client.get("/api/health").json()
    assert health["status"] == "ok"

    scenario = client.get("/api/scenario").json()
    assert scenario["name"] == "服务电商售后业务服装电商选品分析智能体"
    assert len(scenario["skills"]) == 6

    samples = client.get("/api/samples").json()["samples"]
    names = {s["file_name"] for s in samples}
    assert {"价格表.csv", "竞品商品卡.txt", "供应商报价.csv"}.issubset(names)
    dirty = next(s for s in samples if s["file_name"] == "供应商报价_缺成本.csv")
    assert dirty["is_dirty_sample"] is True
    assert dirty["material_type"] == "supplier_quote"


def test_rag_search_endpoint_handles_colloquial_query():
    resp = client.post("/api/search", json={"query": "这个裙子会不会压货", "top_k": 3})
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["ok"] is True
    assert payload["data"]["chunks"]
    assert "库存" in payload["data"]["expanded_query"]


def test_run_sse_emits_trace_and_done():
    with client.stream(
        "POST",
        "/api/run",
        json={
            "message": "请分析这批选品资料",
            "file_names": ["竞品商品卡.txt", "评论摘录.csv", "价格表.csv", "供应商报价.csv", "退货原因.csv"],
        },
    ) as resp:
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers["content-type"]
        events: list[tuple[str, str]] = []
        name = ""
        for line in resp.iter_lines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                events.append((name, line[6:]))

    kinds = [k for k, _ in events]
    assert "trace" in kinds and "done" in kinds
    done = next(data for kind, data in events if kind == "done")
    import json

    payload = json.loads(done)
    assert payload["status"] == "done"
    assert payload["artifacts"]["report"]["metrics"]["risk_total"] > 0

    replay = client.get(f"/api/sessions/{payload['session_id']}")
    assert replay.status_code == 200
    assert replay.json()["session_id"] == payload["session_id"]


def test_upload_rejects_unsupported_type():
    resp = client.post(
        "/api/upload",
        files={"file": ("malware.exe", b"binary", "application/octet-stream")},
    )
    assert resp.status_code == 400


def test_upload_accepts_csv_and_lists_dataset(tmp_path, monkeypatch):
    monkeypatch.setattr("app.main.SAMPLE_DIR", tmp_path)
    content = "SKU,商品名称,吊牌价,活动价,类目\nSKU-X,测试外套,399,299,外套\n".encode("utf-8")
    resp = client.post(
        "/api/upload",
        files={"file": ("上传价格表.csv", content, "text/csv")},
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["file_name"] == "上传价格表.csv"
    assert payload["material_type"] == "price_list"
    assert (tmp_path / "上传价格表.csv").exists()

    datasets = client.get("/api/datasets").json()
    assert len(datasets["datasets"]) == 6
    assert datasets["database"]["available"] is True


def test_database_mode_sse_produces_same_report():
    with client.stream(
        "POST",
        "/api/run",
        json={
            "message": "只从数据库跑一遍选品分析",
            "data_source": "database",
            "db_datasets": [
                "price_list",
                "supplier_quote",
                "return_reason",
                "review",
                "competitor_card",
                "trend_note",
            ],
        },
    ) as resp:
        assert resp.status_code == 200
        events: list[tuple[str, str]] = []
        name = ""
        for line in resp.iter_lines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                events.append((name, line[6:]))

    import json

    payload = json.loads(next(data for kind, data in events if kind == "done"))
    assert payload["status"] == "done"
    metrics = payload["artifacts"]["report"]["metrics"]
    assert metrics["sku_count"] == 5
    assert metrics["risk_total"] == 12
    parse_events = [
        event
        for event in payload["artifacts"]["materials"]
        if event["source"] == "database"
    ]
    assert len(parse_events) == 6


def test_report_markdown_and_pdf_download():
    from app.agent.loop import AgentRunner
    from app.llm.mock import MockLLMClient
    from tests.helpers import DEFAULT_FILES

    state = AgentRunner(MockLLMClient()).run(
        "请分析这批资料并输出选品报告",
        file_names=DEFAULT_FILES,
    )
    markdown = client.get(f"/api/sessions/{state.session_id}/report.md")
    assert markdown.status_code == 200
    assert "选品" in markdown.text
    assert "执行追溯" in markdown.text
    assert "attachment" in markdown.headers["content-disposition"]

    pdf = client.get(f"/api/sessions/{state.session_id}/report.pdf")
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF")
    assert len(pdf.content) > 1000


def test_missing_report_download_returns_404():
    assert client.get("/api/sessions/not_exists/report.md").status_code == 404
    assert client.get("/api/sessions/not_exists/report.pdf").status_code == 404


def test_delete_sample_moves_to_trash(tmp_path, monkeypatch):
    monkeypatch.setattr("app.main.SAMPLE_DIR", tmp_path)
    (tmp_path / "待删资料.csv").write_text("sku,price\nS-1,99\n", encoding="utf-8")

    names = {s["file_name"] for s in client.get("/api/samples").json()["samples"]}
    assert "待删资料.csv" in names

    resp = client.delete("/api/samples/待删资料.csv")
    assert resp.status_code == 200
    assert not (tmp_path / "待删资料.csv").exists()

    # 软删除：文件仍在回收目录，可恢复
    trashed = list((tmp_path / ".trash").iterdir())
    assert len(trashed) == 1 and trashed[0].name.endswith("_待删资料.csv")

    # 回收目录不会被当成资料列出
    names = {s["file_name"] for s in client.get("/api/samples").json()["samples"]}
    assert "待删资料.csv" not in names


def test_delete_sample_rejects_bad_name_and_missing_file(tmp_path, monkeypatch):
    monkeypatch.setattr("app.main.SAMPLE_DIR", tmp_path)
    outside = tmp_path.parent / "escape.csv"
    outside.write_text("x", encoding="utf-8")

    # 带路径成分的名字一律不删：路由层或接口层拒绝，目录外文件不受影响
    resp = client.delete("/api/samples/..%2Fescape.csv")
    assert resp.status_code in (400, 404)
    assert outside.exists()

    assert client.delete("/api/samples/不存在.csv").status_code == 404
