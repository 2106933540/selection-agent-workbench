"""浏览器级前端回归：登录、主题、岗位导航、管理总览卡片和按需加载。

默认对本地开发服务运行；CI 对 `vite preview` 的生产构建运行并断言懒加载 chunk。
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from collections.abc import Generator

import pytest
from playwright.sync_api import Browser, Page, expect, sync_playwright

BASE_URL = os.environ.get("E2E_BASE_URL", "http://127.0.0.1:5179")


@pytest.fixture(scope="session")
def browser() -> Generator[Browser, None, None]:
    with sync_playwright() as playwright:
        options = {"headless": True, "args": ["--no-sandbox"]}
        chrome = os.environ.get("E2E_CHROME") or os.environ.get("CHROME_PATH")
        if chrome:
            options["executable_path"] = chrome
        browser = playwright.chromium.launch(**options)
        yield browser
        browser.close()


@pytest.fixture()
def page(browser: Browser) -> Generator[Page, None, None]:
    context = browser.new_context(base_url=BASE_URL, viewport={"width": 1440, "height": 1000})
    page = context.new_page()
    yield page
    context.close()


def open_agent_card(page: Page, name: str) -> None:
    page.get_by_role("button", name=re.compile("Agent 中心")).click()
    expect(page.get_by_text("5 个单 Agent", exact=True)).to_be_visible(timeout=20_000)
    card = page.locator(".wb-agent-hub-card").filter(has_text=name).first
    expect(card).to_be_visible(timeout=20_000)
    card.get_by_role("button", name="打开 Agent").click()


def sign_in(page: Page, display_name: str) -> None:
    page.goto("/")
    expect(page.get_by_role("heading", name="账号登录")).to_be_visible(timeout=20_000)
    page.locator(".login-demo summary").click()
    page.locator(".login-demo-item").filter(has_text=display_name).click()
    page.locator(".login-primary").click()


def test_login_exposes_demo_accounts_and_role_selection(page: Page) -> None:
    page.goto("/")
    expect(page.get_by_role("heading", name="账号登录")).to_be_visible(timeout=20_000)
    page.locator(".login-demo summary").click()
    expect(page.locator(".login-demo-item")).to_have_count(6)
    page.locator(".login-demo-item").filter(has_text="运营-小张").click()
    expect(page.get_by_label("账号")).to_have_value("operator")
    expect(page.get_by_label("身份")).to_have_value("operator")
    page.locator(".login-primary").click()
    expect(page.get_by_role("heading", name="我的工作")).to_be_visible(timeout=20_000)


def test_operator_lands_on_workbench_queue(page: Page) -> None:
    sign_in(page, "运营-小张")
    expect(page.get_by_role("heading", name="我的工作")).to_be_visible(timeout=20_000)


def test_login_is_default_entry_and_current_tab_can_resume_workspace(page: Page) -> None:
    sign_in(page, "运营-小张")
    expect(page.get_by_role("heading", name="我的工作")).to_be_visible(timeout=20_000)
    expect(page).to_have_url(re.compile(r"/app$"))
    page.reload()
    expect(page.get_by_role("heading", name="我的工作")).to_be_visible(timeout=20_000)
    second_tab = page.context.new_page()
    second_tab.goto("/")
    expect(second_tab.get_by_role("heading", name="账号登录")).to_be_visible(timeout=20_000)
    second_tab.close()
    expect(page.get_by_role("button", name=re.compile("AI 助理"))).to_be_visible()
    expect(page.locator(".wb-sidebar")).to_have_count(1)
    expect(page.locator(".asst-sidebar")).to_have_count(0)
    expect(page.locator(".case-panel")).to_be_visible()


def test_copilot_history_restores_from_server_threads(page: Page) -> None:
    page.route("**/api/ops/copilot/threads", lambda route: route.fulfill(
        status=200,
        content_type="application/json",
        body=json.dumps({"threads": [{
            "id": "thread-server",
            "domain": "选品分析",
            "title": "服务端历史对话",
            "updated_at": "2026-12-24T06:00:00+00:00",
            "created_at": "2026-12-24T05:55:00+00:00",
            "message_count": 2,
            "last_message": "服务端恢复的回答",
        }]}, ensure_ascii=False),
    ))
    page.route("**/api/ops/copilot/threads/thread-server", lambda route: route.fulfill(
        status=200,
        content_type="application/json",
        body=json.dumps({
            "thread_id": "thread-server",
            "messages": [
                {"role": "user", "text": "SKU-B 风险？"},
                {"role": "agent", "text": "## 事实\n\n服务端恢复的回答", "actions": [], "tool_events": [{"name": "get_selection_facts", "ok": True}]},
            ],
        }, ensure_ascii=False),
    ))
    sign_in(page, "运营-小张")
    expect(page.get_by_role("button", name=re.compile("服务端历史对话")).first).to_be_visible(timeout=20_000)
    page.get_by_role("button", name=re.compile("服务端历史对话")).first.click()
    expect(page.get_by_text("服务端恢复的回答", exact=False)).to_be_visible(timeout=20_000)
    expect(page.get_by_text("读取选品事实", exact=True)).to_be_visible()


def test_manager_can_open_audit_log(page: Page) -> None:
    sign_in(page, "主决策-王总")
    expect(page.get_by_text("管理总览", exact=True).first).to_be_visible(timeout=20_000)
    page.get_by_role("button", name=re.compile("审计日志")).click()
    expect(page.get_by_text("最近动作", exact=True)).to_be_visible(timeout=20_000)
    expect(page.get_by_text("按组织隔离 · 仅老板/决策和管理员可读", exact=False)).to_be_visible()


def test_manager_overview_cards_and_lazy_views(page: Page) -> None:
    sign_in(page, "主决策-王总")
    page.get_by_role("button", name=re.compile("管理总览")).click()
    expect(page.get_by_text("管理总览", exact=True).first).to_be_visible(timeout=20_000)
    expect(page.get_by_text("SLA 自动升级", exact=True)).to_be_visible()
    expect(page.get_by_text("待审批", exact=True).first).to_be_visible()
    expect(page.get_by_text("上新交接", exact=True)).to_be_visible()

    # 三个总览卡片现在在独立 chunk 中；切换视图仍然可用。
    page.locator(".wb-management-tools .ant-segmented-item").filter(has_text="审批").click()
    expect(page.get_by_text("待审批", exact=True).first).to_be_visible()
    page.locator(".wb-management-tools .ant-segmented-item").filter(has_text="交接").click()
    expect(page.get_by_text("上新交接", exact=True)).to_be_visible()
    page.locator(".wb-management-tools .ant-segmented-item").filter(has_text="工作流").click()
    expect(page.get_by_text("工作流与报告", exact=True)).to_be_visible()


def test_copilot_renders_tool_trace_and_proposed_action(page: Page) -> None:
    sign_in(page, "运营-小张")
    page.get_by_role("button", name=re.compile("选品分析")).first.click()
    expect(page.get_by_role("button", name="运行分析", exact=True)).to_be_visible(timeout=20_000)

    def fulfill(route):
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({
                "answer": "## 事实\n\nSKU-B 当前成本是 128 元。",
                "actions": [{
                    "type": "recalc_selection",
                    "label": "按新参数重算",
                    "description": "派生新会话并保留上一轮报告",
                    "auto": False,
                    "instruction": "SKU-B 成本降到 50",
                }],
                "tool_events": [
                    {"name": "get_selection_facts", "ok": True, "summary": "读取当前选品事实"},
                    {"name": "propose_ui_action", "ok": True, "summary": "生成动作"},
                ],
            }, ensure_ascii=False),
        )

    page.route("**/api/ops/agent/chat", fulfill)
    page.route("**/api/ops/runs", lambda route: route.fulfill(status=200, content_type="application/json", body='{"ok":true}'))
    page.locator(".ops-prompt-row textarea").fill("SKU-B 成本降到 50 会怎样？")
    page.locator(".ops-prompt-row button.ant-btn-primary").click()

    expect(page.get_by_text("工具调用", exact=True)).to_be_visible()
    expect(page.get_by_text("读取选品事实", exact=True)).to_be_visible()
    expect(page.get_by_text("生成动作", exact=True)).to_be_visible()
    expect(page.get_by_text("SKU-B 当前成本是 128 元。", exact=False)).to_be_visible()
    expect(page.get_by_role("button", name="按新参数重算", exact=True)).to_be_visible()


def test_production_bundle_loads_management_chunks_on_demand(page: Page) -> None:
    if os.environ.get("E2E_ASSERT_CHUNKS") != "1":
        pytest.skip("仅在 vite preview 生产构建下断言 chunk 请求")
    requests: list[str] = []
    page.on("request", lambda request: requests.append(request.url))

    page.goto("/")
    expect(page.get_by_role("heading", name="账号登录")).to_be_visible(timeout=20_000)
    assert not any(Path(url.split("?")[0]).name.startswith("App-") for url in requests), "登录页不应加载工作台 App chunk"

    sign_in(page, "主决策-王总")
    page.get_by_role("button", name=re.compile("管理总览")).click()
    expect(page.get_by_text("SLA 自动升级", exact=True)).to_be_visible(timeout=20_000)
    assert any(Path(url.split("?")[0]).name.startswith("App-") for url in requests), "登录后应加载 App chunk"
    assert any("ManagementSlaCard-" in url for url in requests), "SLA 卡片应按需加载"
    assert any("ManagementApprovalCard-" in url for url in requests), "审批卡片应按需加载"
    assert any("ManagementHandoffCard-" in url for url in requests), "交接卡片应按需加载"

    page.get_by_role("button", name=re.compile("审计日志")).click()
    expect(page.get_by_text("最近动作", exact=True)).to_be_visible(timeout=20_000)
    assert any("AuditPage-" in url for url in requests), "审计页应按需加载"

def test_manager_agent_center_lists_five_single_agents(page: Page) -> None:
    sign_in(page, "主决策-王总")
    page.get_by_role("button", name=re.compile("Agent 中心")).click()
    expect(page.get_by_text("5 个单 Agent", exact=True)).to_be_visible(timeout=20_000)
    expect(page.get_by_role("button", name="竞品监控")).to_have_count(0)
    expect(page.get_by_role("button", name="自动化任务")).to_have_count(0)
    for name in ["客服问题归因", "上线复盘", "竞品监控", "自动化任务", "通用运营问答"]:
        expect(page.get_by_text(name, exact=False).first).to_be_visible()
    expect(page.get_by_text("已接入", exact=True).first).to_be_visible()


def test_competitor_monitor_page_shows_price_band_and_alerts(page: Page) -> None:
    analysis = {
        "agent": "competitor_monitor",
        "snapshot_count": 2,
        "history_count": 3,
        "price_band": {"low": 199, "median": 229.5, "high": 260, "sample_count": 2},
        "position": "above_median",
        "alerts": [{
            "key": "C-1", "sku": "C-1", "name": "竞品 A", "type": "price_drop", "severity": "high",
            "message": "竞品价格下降 13.3%（300 → 260）", "previous": 300, "latest": 260, "delta": -0.1333,
        }],
        "severity": "high",
        "summary": "发现 1 条竞品变化，其中 1 条高优先级；价格带 199–260。",
        "recommendations": ["先核对竞品是否参加活动/临时降价，再评估是否跟价。"],
        "latest_snapshots": [{
            "id": "c1", "sku": "C-1", "name": "竞品 A", "price": 260, "rating": 4.3,
            "reviews_count": 1300, "source": "test", "captured_at": "2026-12-21T00:00:00+00:00",
        }],
    }
    page.route("**/api/ops/competitor/overview", lambda route: route.fulfill(
        status=200, content_type="application/json",
        body=json.dumps({
            "snapshots": analysis["latest_snapshots"],
            "analysis": analysis,
            "feed": {"configured": False, "mode": "disabled", "description": "未配置"},
            "latest_workflow": None,
        }, ensure_ascii=False),
    ))
    sign_in(page, "主决策-王总")
    open_agent_card(page, "竞品监控")
    expect(page.get_by_text("竞品监控 Agent", exact=True)).to_be_visible(timeout=20_000)
    expect(page.get_by_text("199–260", exact=True)).to_be_visible()
    expect(page.get_by_text("竞品价格下降 13.3%", exact=False).first).to_be_visible()


def test_automation_page_runs_checks_without_auto_publish(page: Page) -> None:
    page.route("**/api/ops/automation/overview", lambda route: route.fulfill(
        status=200, content_type="application/json",
        body=json.dumps({
            "rules": [{"id": "selection", "label": "选品确认检查", "description": "待确认选品生成提醒"}],
            "latest_workflow": None,
            "schedule": {"enabled": True, "interval_minutes": 1440, "scheduler_mode": "inline"},
        }, ensure_ascii=False),
    ))
    page.route("**/api/ops/automation/run", lambda route: route.fulfill(
        status=200, content_type="application/json",
        body=json.dumps({
            "agent": "automation", "workflow_id": "automation_e2e", "checked_at": "2026-12-24T06:00:00+00:00",
            "summary": "完成自动化检查：SLA 升级 1 条，上新资料提醒 0 条，竞品变化 0 条。",
            "sla_created": 1, "material_reminders": [],
            "competitor": {"alerts": 0, "status": "empty"},
            "no_auto_publish": True,
        }, ensure_ascii=False),
    ))
    sign_in(page, "主决策-王总")
    open_agent_card(page, "自动化任务")
    expect(page.get_by_text("自动化任务 Agent", exact=True)).to_be_visible(timeout=20_000)
    expect(page.get_by_text("选品确认检查", exact=True)).to_be_visible()
    page.get_by_role("button", name=re.compile("立即运行自动化检查")).click()
    expect(page.get_by_text("完成自动化检查：SLA 升级 1 条", exact=False)).to_be_visible(timeout=20_000)
    expect(page.get_by_text("不自动发布", exact=True).first).to_be_visible()

def test_voice_agent_page_shows_llm_summary_and_workflow(page: Page) -> None:
    page.route("**/api/ops/workspace", lambda route: route.fulfill(
        status=200, content_type="application/json",
        body=json.dumps({
            "tasks": [], "materials": [], "runs": [],
            "feedback": [{"id": "f1", "kind": "商品评价", "text": "尺码偏小，页面描述不清楚"}],
        }, ensure_ascii=False),
    ))
    page.route("**/api/ops/voice/analyze", lambda route: route.fulfill(
        status=200, content_type="application/json",
        body=json.dumps({
            "agent": "voice", "sample_count": 1,
            "themes": [{"name": "尺码偏小或信息不清", "count": 1, "evidence": [{"id": "f1", "kind": "商品评价", "text": "尺码偏小，页面描述不清楚"}]}],
            "summary": "本次分析 1 条样本，主要问题是尺码偏小或信息不清。",
            "recommendations": ["优先核对尺码相关原始反馈。"],
            "workflow_id": "voice_e2e", "method": "关键词主题 + LLM 摘要", "model": "deepseek-chat",
        }, ensure_ascii=False),
    ))
    sign_in(page, "运营-小张")
    page.get_by_role("button", name=re.compile("客服归因")).click()
    expect(page.get_by_text("客服样本", exact=True).first).to_be_visible(timeout=20_000)
    page.get_by_role("button", name=re.compile("分析主题")).click()
    expect(page.get_by_text("Agent 归因摘要", exact=True)).to_be_visible(timeout=20_000)
    expect(page.get_by_text("本次分析 1 条样本，主要问题是尺码偏小或信息不清。", exact=True)).to_be_visible()

def test_connector_page_replaces_duplicate_more_entries(page: Page) -> None:
    sign_in(page, "主决策-王总")
    page.get_by_role("button", name=re.compile("连接器")).click()
    expect(page.get_by_text("系统连接器", exact=True)).to_be_visible(timeout=20_000)
    expect(page.get_by_text("去竞品监控查看价格带和告警", exact=False)).to_be_visible()
    expect(page.get_by_text("单 Agent 路线", exact=True)).to_have_count(0)
    expect(page.get_by_text("快速入口", exact=True)).to_have_count(0)
    expect(page.get_by_text("客服样本", exact=True)).to_have_count(0)
    expect(page.get_by_text("更多", exact=True)).to_have_count(0)

def _raw_task(index: int, status: str = "routed") -> dict:
    return {
        "id": f"task_{index}",
        "title": f"分页任务 {index}",
        "goal": f"分页任务 {index}",
        "skill_id": "selection",
        "skill_label": "选品分析",
        "route": "selection",
        "status": status,
        "message": "等待处理",
        "workflow_id": None,
        "required_inputs": [],
        "missing_inputs": [],
        "questions": [],
        "planner": "llm",
        "auto_run": False,
        "result": None,
        "created_at": "2026-12-24T08:00:00+00:00",
        "updated_at": "2026-12-24T08:00:00+00:00",
    }


def test_ai_assistant_asks_for_missing_inputs(page: Page) -> None:
    skill = {
        "id": "listing", "label": "商品上新", "description": "生成上新方案", "route": "listing",
        "icon": "listing", "permission": "listing:prepare", "permission_label": "上新准备权限",
        "required_inputs": ["目标 SKU"], "examples": ["把 SKU 做成上新方案"], "available": True,
    }
    missing = {
        "task": {
            **_raw_task(1, "needs_input"),
            "skill_id": "listing", "skill_label": "商品上新", "route": "listing",
            "required_inputs": ["目标 SKU"], "missing_inputs": ["目标 SKU"],
            "questions": ["请补充：目标 SKU"], "message": "还需要补充目标 SKU",
        },
        "plan": {
            "skill": skill, "skill_id": "listing", "available": True, "confidence": 0.88,
            "matched_keywords": [], "message": "还需要补充目标 SKU", "route": "listing",
            "required_inputs": ["目标 SKU"], "missing_inputs": ["目标 SKU"],
            "questions": ["请补充：目标 SKU"], "auto_run": False,
            "suggested_prompt": "把 SKU-A 做成淘宝上新方案", "planner": "llm",
        },
    }

    def fulfill(route):
        if route.request.method == "GET":
            route.fulfill(status=200, content_type="application/json", body='{"tasks": []}')
        else:
            route.fulfill(status=200, content_type="application/json", body=json.dumps(missing, ensure_ascii=False))

    page.route("**/api/assistant/tasks**", fulfill)
    sign_in(page, "运营-小张")
    page.get_by_role("button", name=re.compile("AI 助理")).click()
    expect(page.get_by_role("heading", name=re.compile("Hello"))).to_be_visible(timeout=20_000)
    page.locator(".asst-composer-input").fill("把 SKU-A 做成淘宝上新方案")
    page.locator(".asst-send-button").click()
    expect(page.locator(".asst-plan-error")).to_contain_text("请补充：目标 SKU", timeout=20_000)
    expect(page.get_by_role("heading", name=re.compile("Hello"))).to_be_visible()


def test_ai_task_center_uses_server_pagination(page: Page) -> None:
    def fulfill(route):
        from urllib.parse import parse_qs, urlparse
        query = parse_qs(urlparse(route.request.url).query)
        current = int(query.get("page", ["1"])[0])
        size = int(query.get("page_size", ["15"])[0])
        start = (current - 1) * size + 1
        tasks = [_raw_task(index) for index in range(start, min(start + size, 33))]
        route.fulfill(status=200, content_type="application/json", body=json.dumps({
            "tasks": tasks, "total": 32, "page": current, "page_size": size,
            "has_more": current * size < 32,
            "summary": {"open": 32, "attention": 0, "total": 32},
        }, ensure_ascii=False))

    page.route("**/api/assistant/tasks**", fulfill)
    sign_in(page, "运营-小张")
    page.get_by_role("button", name=re.compile("任务中心")).click()
    expect(page.get_by_text("共 32 条", exact=True)).to_be_visible(timeout=20_000)
    expect(page.get_by_text("分页任务 1", exact=False).first).to_be_visible()
    page.locator(".wb-ai-task-pagination .ant-pagination-item-2").click()
    expect(page.get_by_text("分页任务 16", exact=False).first).to_be_visible(timeout=20_000)


def test_notification_center_opens_from_unified_topbar(page: Page) -> None:
    sign_in(page, "主决策-王总")
    page.locator(".wb-notification-button").click()
    expect(page.locator(".ant-drawer-content")).to_contain_text("通知中心", timeout=20_000)
    expect(page.locator(".ant-drawer-content")).to_contain_text("待审批", timeout=20_000)


def test_mobile_ai_home_uses_shared_shell_and_accessible_controls(page: Page) -> None:
    sign_in(page, "运营-小张")
    page.get_by_role("button", name=re.compile("AI 助理")).click()
    expect(page.get_by_role("heading", name=re.compile("Hello"))).to_be_visible(timeout=20_000)
    page.set_viewport_size({"width": 390, "height": 844})
    expect(page.get_by_role("heading", name=re.compile("Hello"))).to_be_visible(timeout=20_000)
    expect(page.locator("main")).to_have_count(1)
    expect(page.get_by_role("link", name="跳到主要内容")).to_be_visible()
    expect(page.get_by_role("button", name="发送任务")).to_be_visible()
    page.get_by_role("button", name="打开导航菜单").click()
    expect(page.locator(".wb-sidebar.open")).to_be_visible()

def _case_summary(case_id: str = "selection_case_1") -> dict:
    return {
        "id": case_id, "kind": "selection", "title": "SKU-A · 轻薄短款羽绒服", "sku": "SKU-A",
        "product_name": "轻薄短款羽绒服", "channel": "淘宝", "stage": "待运营确认", "stage_key": "operator_confirm",
        "next_role": "operator", "next_role_label": "运营", "next_action": "确认选品结论", "action_type": "confirm_selection",
        "status": "open", "summary": "建议主推 SKU-A：毛利空间和渠道匹配度较好。", "risk_level": "warning",
        "created_by": "运营-小张", "created_at": "2026-12-24T16:00:00+00:00", "updated_at": "2026-12-24T16:30:00+00:00",
        "age_hours": 1.5, "due_at": "2026-12-25T04:30:00+00:00", "sla_hours": 12, "overdue": False,
        "evidence_count": 2, "artifact_count": 1, "pending_approval_count": 0,
        "selection_workflow_id": case_id, "selection_session_id": "sess_case_1", "handoff_id": None,
        "listing_workflow_id": None, "review_workflow_id": None, "market_workflow_id": None, "workflow_ids": [case_id],
        "key_metrics": {"gross_margin_rate": 0.34, "risk_total": 2, "recommend_count": 1, "sku_count": 2},
        "tasks": [], "my_action": True, "comment_count": 0, "mentions_me": 0,
        "policy_status": "pass", "policy_checks": [],
    }


def test_case_workbench_role_queue_detail_and_confirm_action(page: Page) -> None:
    case = _case_summary()
    detail = {**case, "handoff": None, "handoffs": [], "approvals": [], "timeline": [{"at": "2026-12-24T16:00:00+00:00", "kind": "workflow", "title": "创建 选品分析 · SKU-A", "by": "运营-小张"}],
              "comments": [], "reminders": [],
              "evidence": [{"id": "ev1", "source_type": "price_table", "source_id": "SKU-A-price", "snippet": "SKU-A 成本与售价测算：目标毛利率 34%", "location": "选品测算"}],
              "workflows": [{"id": case["id"], "type": "selection", "title": "选品分析 · SKU-A", "status": "pending_approval", "current_step": "", "sku": "SKU-A", "created_at": "2026-12-24T16:00:00+00:00", "updated_at": "2026-12-24T16:30:00+00:00"}]}
    confirm_urls = []

    def list_cases(route):
        if "scope=mine" in route.request.url:
            route.fulfill(status=200, content_type="application/json", body=json.dumps({"cases": [case], "summary": {"mine": 1, "overdue": 0, "open": 1, "completed": 0, "total": 1}, "role": "operator", "scope": "mine"}, ensure_ascii=False))
        else:
            route.fulfill(status=200, content_type="application/json", body=json.dumps({"cases": [case], "summary": {"mine": 1, "overdue": 0, "open": 1, "completed": 0, "total": 1}, "role": "operator", "scope": "all"}, ensure_ascii=False))

    page.route("**/api/cases?scope=*", list_cases)
    page.route("**/api/cases/selection_case_1", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(detail, ensure_ascii=False)))
    page.route("**/api/workflows/selection/sess_case_1/confirm", lambda route: (confirm_urls.append(route.request.url), route.fulfill(status=200, content_type="application/json", body='{"workflow": {}}')))
    sign_in(page, "运营-小张")
    expect(page.get_by_role("heading", name="我的工作")).to_be_visible(timeout=20_000)
    expect(page.locator(".case-table tbody tr")).to_have_count(1)
    expect(page.get_by_text("SKU-A · 轻薄短款羽绒服", exact=True)).to_be_visible()
    page.locator(".case-table tbody tr").click()
    expect(page.locator(".case-detail-drawer")).to_be_visible()
    expect(page.get_by_text("下一步 · 确认选品结论", exact=True)).to_be_visible()
    expect(page.get_by_text("SKU-A 成本与售价测算：目标毛利率 34%", exact=True)).to_be_visible()
    page.get_by_role("button", name="确认选品结论", exact=True).click()
    expect(page.get_by_text("已确认选品结论，案件进入主决策审批", exact=False)).to_be_visible(timeout=20_000)
    assert confirm_urls, "确认选品结论应调用现有 workflow 确认接口"

def test_case_inline_rejection_requires_reason_and_updates_case(page: Page) -> None:
    summary = {**_case_summary(), "stage": "待主决策审批", "stage_key": "manager_selection", "next_role": "manager", "next_role_label": "主决策", "next_action": "审批选品结论", "action_type": "open_approvals", "my_action": True, "pending_approval_count": 1}
    approval = {"id": "apr_case_1", "workflow_id": "selection_case_1", "title": "审批选品结论 · SKU-A", "status": "pending", "requested_by": "运营-小张", "created_at": "2026-12-24T16:30:00+00:00", "diff": {"kind": "new", "items": [{"field": "预估毛利率", "before": None, "after": "34.0%"}, {"field": "风险项", "before": None, "after": 2}]}}
    detail = {**summary, "handoff": None, "handoffs": [], "approvals": [approval], "timeline": [{"at": "2026-12-24T16:00:00+00:00", "kind": "workflow", "title": "创建 选品分析 · SKU-A", "by": "运营-小张"}], "comments": [], "reminders": [], "evidence": [], "workflows": [{"id": "selection_case_1", "type": "selection", "title": "选品分析 · SKU-A", "status": "pending_approval", "current_step": "", "sku": "SKU-A", "created_at": "2026-12-24T16:00:00+00:00", "updated_at": "2026-12-24T16:30:00+00:00"}]}
    state = {"summary": summary, "detail": detail}
    bodies = []

    def cases(route):
        payload = state["summary"]
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"cases": [payload], "summary": {"mine": 1 if payload["status"] == "open" else 0, "overdue": 0, "open": 1 if payload["status"] == "open" else 0, "completed": 0, "total": 1}, "role": "manager", "scope": "all" if "scope=all" in route.request.url else "mine"}, ensure_ascii=False))

    def get_detail(route):
        route.fulfill(status=200, content_type="application/json", body=json.dumps(state["detail"], ensure_ascii=False))

    def decide(route):
        body = json.loads(route.request.post_data or "{}")
        bodies.append(body)
        assert body["decision"] == "rejected"
        reason = body["comment"]
        state["detail"]["approvals"][0].update(status="rejected", comment=reason, decided_by="主决策-王总")
        changes = {"status": "rejected", "stage": "选品结论被驳回", "next_role": "operator", "next_role_label": "运营", "next_action": "查看驳回原因", "action_type": "open_workflow", "my_action": False, "pending_approval_count": 0}
        state["summary"].update(changes)
        state["detail"].update(changes)
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"approval": state["detail"]["approvals"][0], "workflow": {"id": "selection_case_1", "status": "rejected"}}, ensure_ascii=False))

    page.route("**/api/cases?scope=*", cases)
    page.route("**/api/cases/selection_case_1", get_detail)
    page.route("**/api/workflows/approvals/apr_case_1/decision", decide)
    sign_in(page, "主决策-王总")
    expect(page.locator(".case-table tbody tr")).to_have_count(1, timeout=20_000)
    page.locator(".case-table tbody tr").click()
    expect(page.locator("#case-approval-panel")).to_be_visible()
    expect(page.locator("#case-approval-panel")).to_contain_text("预估毛利率")
    expect(page.locator("#case-approval-panel")).to_contain_text("34.0%")
    page.locator("#case-approval-panel").get_by_role("button", name=re.compile(r"驳\s*回")).click()
    expect(page.locator(".ant-modal-title")).to_contain_text("驳回审批项")
    page.get_by_role("button", name="确认驳回", exact=True).click()
    expect(page.get_by_text("驳回必须填写原因", exact=True)).to_be_visible(timeout=20_000)
    assert not bodies, "没有驳回原因时不能提交审批接口"
    reason = "毛利假设过于乐观，请补齐退货数据后重新提交"
    page.locator("#case-decision-comment").fill(reason)
    page.get_by_role("button", name="确认驳回", exact=True).click()
    expect(page.get_by_text("已驳回，原因已记录", exact=False)).to_be_visible(timeout=20_000)
    expect(page.locator("#case-approval-panel")).to_have_count(0)
    expect(page.locator(".case-approval-comment")).to_contain_text(reason)
    expect(page.get_by_text("选品结论被驳回", exact=False).first).to_be_visible()
    assert bodies and bodies[-1]["comment"] == reason

def test_case_inline_approval_uses_existing_decision_endpoint(page: Page) -> None:
    summary = {**_case_summary(), "stage": "待主决策审批", "stage_key": "manager_selection", "next_role": "manager", "next_role_label": "主决策", "next_action": "审批选品结论", "action_type": "open_approvals", "my_action": True, "pending_approval_count": 1}
    approval = {"id": "apr_case_2", "workflow_id": "selection_case_1", "title": "审批选品结论 · SKU-A", "status": "pending", "requested_by": "运营-小张", "created_at": "2026-12-24T16:30:00+00:00", "diff": {"kind": "new", "items": [{"field": "预估毛利率", "before": None, "after": "34.0%"}]}}
    detail = {**summary, "handoff": None, "handoffs": [], "approvals": [approval], "timeline": [], "comments": [], "reminders": [], "evidence": [], "workflows": []}
    state = {"summary": summary, "detail": detail}
    bodies = []

    def cases(route):
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"cases": [state["summary"]], "summary": {"mine": 1 if state["summary"]["status"] == "open" else 0, "overdue": 0, "open": 1, "completed": 0, "total": 1}, "role": "manager", "scope": "mine"}, ensure_ascii=False))

    def decide(route):
        body = json.loads(route.request.post_data or "{}")
        bodies.append(body)
        state["detail"]["approvals"][0].update(status="approved", comment=body.get("comment", ""), decided_by="主决策-王总")
        changes = {"stage": "待上新接手", "stage_key": "listing_handoff", "next_role": "listing", "next_role_label": "上新", "next_action": "接手上新案件", "action_type": "accept_handoff", "my_action": False, "pending_approval_count": 0}
        state["summary"].update(changes)
        state["detail"].update(changes)
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"approval": state["detail"]["approvals"][0], "workflow": {"id": "selection_case_1", "status": "approved"}}, ensure_ascii=False))

    page.route("**/api/cases?scope=*", cases)
    page.route("**/api/cases/selection_case_1", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(state["detail"], ensure_ascii=False)))
    page.route("**/api/workflows/approvals/apr_case_2/decision", decide)
    sign_in(page, "主决策-王总")
    expect(page.locator(".case-table tbody tr")).to_have_count(1, timeout=20_000)
    page.locator(".case-table tbody tr").click()
    page.locator("#case-approval-panel").get_by_role("button", name=re.compile(r"批\s*准")).click()
    expect(page.locator(".ant-modal-title")).to_contain_text("批准审批项")
    note = "同意，按小单试销执行"
    page.locator("#case-decision-comment").fill(note)
    page.get_by_role("button", name="确认批准", exact=True).click()
    expect(page.get_by_text("已批准，案件状态已更新", exact=False)).to_be_visible(timeout=20_000)
    expect(page.locator("#case-approval-panel")).to_have_count(0)
    expect(page.locator(".case-approval-comment")).to_contain_text(note)
    expect(page.get_by_text("待上新接手", exact=False).first).to_be_visible()
    assert bodies and bodies[-1]["decision"] == "approved" and bodies[-1]["comment"] == note

def test_case_discussion_mention_posts_and_highlights(page: Page) -> None:
    summary = _case_summary()
    detail = {**summary, "handoff": None, "handoffs": [], "approvals": [], "timeline": [], "comments": [], "reminders": [], "evidence": [], "workflows": []}
    state = {"summary": summary, "detail": detail}
    bodies = []
    people = [{"id": "u_listing", "name": "上新-小李", "username": "listing", "role": "listing", "role_label": "上新专员"}, {"id": "u_manager", "name": "主决策-王总", "username": "manager", "role": "manager", "role_label": "主决策"}]

    def cases(route):
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"cases": [state["summary"]], "summary": {"mine": 1, "overdue": 0, "open": 1, "completed": 0, "total": 1}, "role": "operator", "scope": "mine"}, ensure_ascii=False))

    def post_comment(route):
        body = json.loads(route.request.post_data or "{}")
        bodies.append(body)
        comment = {"id": "cmt_case_1", "case_id": "selection_case_1", "author_id": "u_operator", "author_name": "运营-小张", "author_role": "operator", "body": body["body"], "mentions": [people[0]], "created_at": "2026-12-24T18:20:00+00:00"}
        state["detail"]["comments"].append(comment)
        state["detail"]["comment_count"] = 1
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"comment": comment}, ensure_ascii=False))

    page.route("**/api/cases?scope=*", cases)
    page.route("**/api/cases/selection_case_1", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(state["detail"], ensure_ascii=False)))
    page.route("**/api/cases/mentionable-users", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps({"users": people}, ensure_ascii=False)))
    page.route("**/api/cases/selection_case_1/comments", post_comment)
    sign_in(page, "运营-小张")
    expect(page.locator(".case-table tbody tr")).to_have_count(1, timeout=20_000)
    page.locator(".case-table tbody tr").click()
    expect(page.locator(".case-comments-card")).to_be_visible()
    page.locator(".case-mention-pick").filter(has_text="@上新-小李").click()
    expect(page.locator("#case-comment-input")).to_have_value(re.compile("@上新-小李"))
    page.locator("#case-comment-input").fill("@上新-小李 请核对 SKU-A 的尺码表和主图 brief")
    page.get_by_role("button", name="发表评论", exact=True).click()
    expect(page.get_by_text("评论已发布，被提及的成员会收到提醒", exact=False)).to_be_visible(timeout=20_000)
    expect(page.locator(".case-comment p")).to_contain_text("请核对 SKU-A 的尺码表")
    expect(page.locator(".case-comment .case-mention")).to_have_text("@上新-小李")
    assert bodies and "@上新-小李" in bodies[-1]["body"]


def test_case_nudge_escalates_overdue_work_to_target_role(page: Page) -> None:
    summary = {**_case_summary(), "overdue": True, "my_action": False}
    detail = {**summary, "handoff": None, "handoffs": [], "approvals": [], "timeline": [], "comments": [], "reminders": [], "evidence": [], "workflows": []}
    state = {"summary": summary, "detail": detail}
    bodies = []

    def post_nudge(route):
        body = json.loads(route.request.post_data or "{}")
        bodies.append(body)
        reminder = {"id": "rem_case_1", "workflow_id": "selection_case_1", "target_role": "operator", "target_user": "", "level": "urgent", "message": "请尽快处理：确认选品结论（Case selection_case_1）", "status": "open", "created_by": "主决策-王总", "created_at": "2026-12-24T18:30:00+00:00", "due_at": summary["due_at"], "source": "case_nudge", "dedupe_key": "", "resolved_at": ""}
        state["detail"]["reminders"].append(reminder)
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"reminder": reminder, "case_id": "selection_case_1"}, ensure_ascii=False))

    page.route("**/api/cases?scope=*", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps({"cases": [state["summary"]], "summary": {"mine": 1, "overdue": 1, "open": 1, "completed": 0, "total": 1}, "role": "manager", "scope": "mine"}, ensure_ascii=False)))
    page.route("**/api/cases/selection_case_1", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(state["detail"], ensure_ascii=False)))
    page.route("**/api/cases/mentionable-users", lambda route: route.fulfill(status=200, content_type="application/json", body='{"users": []}'))
    page.route("**/api/cases/selection_case_1/nudge", post_nudge)
    sign_in(page, "主决策-王总")
    expect(page.locator(".case-table tbody tr")).to_have_count(1, timeout=20_000)
    page.locator(".case-table tbody tr").click()
    expect(page.locator(".case-next-card")).to_contain_text("等待运营处理")
    page.get_by_role("button", name="超时升级催办", exact=True).click()
    expect(page.get_by_text("已发送紧急催办并升级提醒", exact=False)).to_be_visible(timeout=20_000)
    expect(page.get_by_text("催办与提醒", exact=False)).to_be_visible()
    expect(page.locator(".case-reminder-row")).to_contain_text("确认选品结论")
    assert bodies and bodies[-1]["urgent"] is True


def test_mention_notification_opens_the_case_detail(page: Page) -> None:
    summary = {**_case_summary(), "comment_count": 1, "mentions_me": 1}
    detail = {**summary, "handoff": None, "handoffs": [], "approvals": [], "timeline": [], "comments": [], "reminders": [], "evidence": [], "workflows": []}
    reminder = {"id": "rem_mention_1", "workflow_id": "selection_case_1", "target_role": "listing", "target_user": "listing", "level": "info", "message": "主决策-王总 在 Case 评论中提到你：@上新-小李 请核对 SKU-B 尺码表", "status": "open", "created_by": "主决策-王总", "created_at": "2026-12-24T18:30:00+00:00", "due_at": "", "source": "case_mention", "dedupe_key": "dedupe", "resolved_at": ""}
    page.route("**/api/management/my-reminders", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps({"reminders": [reminder]}, ensure_ascii=False)))
    page.route("**/api/cases?scope=*", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps({"cases": [summary], "summary": {"mine": 0, "overdue": 0, "open": 1, "completed": 0, "total": 1}, "role": "listing", "scope": "all"}, ensure_ascii=False)))
    page.route("**/api/cases/selection_case_1", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(detail, ensure_ascii=False)))
    page.route("**/api/cases/mentionable-users", lambda route: route.fulfill(status=200, content_type="application/json", body='{"users": []}'))
    sign_in(page, "上新-小李")
    page.locator(".wb-notification-button").click()
    expect(page.locator(".wb-notification-drawer")).to_contain_text("催办与提及", timeout=20_000)
    page.locator(".wb-notification-drawer .wb-notification-row").filter(has_text="提及").click()
    expect(page.locator(".case-detail-head h2")).to_contain_text("SKU-A", timeout=20_000)
    expect(page.locator(".case-detail-head h2")).to_contain_text("轻薄短款羽绒服")

def test_boss_policy_page_updates_org_sla_and_risk_rules(page: Page) -> None:
    policy = {"org_id": "demo", "operator_sla_hours": 12, "manager_sla_hours": 24, "listing_sla_hours": 24, "min_gross_margin": 0.30, "max_risk_total": 3, "updated_by": "", "updated_at": ""}
    bodies = []

    def get_policy(route):
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"policy": policy, "defaults": {}}, ensure_ascii=False))

    def put_policy(route):
        body = json.loads(route.request.post_data or "{}")
        bodies.append(body)
        policy.update(body)
        policy["updated_by"] = "主决策-王总"
        policy["updated_at"] = "2026-12-24T19:00:00+00:00"
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"policy": policy}, ensure_ascii=False))

    page.route("**/api/policies/case", lambda route: put_policy(route) if route.request.method == "PUT" else get_policy(route))
    sign_in(page, "主决策-王总")
    page.get_by_role("button", name=re.compile("业务策略")).click()
    expect(page.locator(".wb-policy-page")).to_be_visible(timeout=20_000)
    expect(page.locator("#policy-operator-sla")).to_have_value("12")
    page.locator("#policy-operator-sla").fill("4")
    page.locator("#policy-manager-sla").fill("8")
    page.locator("#policy-listing-sla").fill("16")
    page.locator("#policy-margin").fill("40")
    page.locator("#policy-risk").fill("1")
    page.get_by_role("button", name="保存策略", exact=True).click()
    expect(page.get_by_text("策略已保存，新的 SLA 与风险准入立即应用于 Case", exact=False)).to_be_visible(timeout=20_000)
    assert bodies and bodies[-1]["operator_sla_hours"] == 4 and bodies[-1]["min_gross_margin"] == 0.4 and bodies[-1]["max_risk_total"] == 1


def test_case_policy_exception_approval_requires_special_reason(page: Page) -> None:
    summary = {**_case_summary(), "stage": "待主决策审批", "stage_key": "manager_selection", "next_role": "manager", "next_role_label": "主决策", "next_action": "审批选品结论", "action_type": "open_approvals", "my_action": True, "pending_approval_count": 1, "policy_status": "fail", "policy_checks": [{"key": "gross_margin", "label": "预估毛利率", "actual": 0.34, "expected": "≥ 40.0%", "passed": False}, {"key": "risk_total", "label": "风险项", "actual": 2, "expected": "≤ 1", "passed": False}]}
    approval = {"id": "apr_policy_1", "workflow_id": "selection_case_1", "title": "审批选品结论 · SKU-A", "status": "pending", "requested_by": "运营-小张", "created_at": "2026-12-24T16:30:00+00:00", "diff": {"kind": "new", "items": [{"field": "预估毛利率", "before": None, "after": "34.0%"}]}}
    detail = {**summary, "handoff": None, "handoffs": [], "approvals": [approval], "timeline": [], "comments": [], "reminders": [], "evidence": [], "workflows": []}
    state = {"summary": summary, "detail": detail}
    bodies = []

    def decide(route):
        body = json.loads(route.request.post_data or "{}")
        bodies.append(body)
        state["detail"]["approvals"][0].update(status="approved", comment=body.get("comment", ""), decided_by="主决策-王总")
        state["detail"].update({"stage": "待上新接手", "stage_key": "listing_handoff", "next_role": "listing", "next_role_label": "上新", "next_action": "接手上新案件", "action_type": "accept_handoff", "my_action": False, "pending_approval_count": 0})
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"approval": state["detail"]["approvals"][0], "workflow": {"id": "selection_case_1", "status": "approved"}}, ensure_ascii=False))

    page.route("**/api/cases?scope=*", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps({"cases": [state["summary"]], "summary": {"mine": 1, "overdue": 0, "open": 1, "completed": 0, "total": 1}, "role": "manager", "scope": "mine"}, ensure_ascii=False)))
    page.route("**/api/cases/selection_case_1", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(state["detail"], ensure_ascii=False)))
    page.route("**/api/cases/mentionable-users", lambda route: route.fulfill(status=200, content_type="application/json", body='{"users": []}'))
    page.route("**/api/workflows/approvals/apr_policy_1/decision", decide)
    sign_in(page, "主决策-王总")
    expect(page.locator(".case-table tbody tr")).to_have_count(1, timeout=20_000)
    page.locator(".case-table tbody tr").click()
    expect(page.locator(".case-policy-card")).to_contain_text("例外 · 需特批")
    expect(page.locator(".case-policy-card")).to_contain_text("不通过")
    page.locator("#case-approval-panel").get_by_role("button", name=re.compile(r"批\s*准")).click()
    expect(page.locator(".ant-modal-title")).to_contain_text("批准审批项")
    page.get_by_role("button", name="确认批准", exact=True).click()
    expect(page.get_by_text("策略例外必须填写特批说明", exact=True)).to_be_visible(timeout=20_000)
    assert not bodies, "策略例外不填说明不能提交"
    page.locator("#case-decision-comment").fill("毛利率略低于策略线，同意小单试销并设置两周复盘")
    page.get_by_role("button", name="确认批准", exact=True).click()
    expect(page.get_by_text("已批准，案件状态已更新", exact=False)).to_be_visible(timeout=20_000)
    assert bodies and bodies[-1]["comment"].startswith("毛利率略低于策略线")

def test_real_csv_upload_mapping_error_preview_import_and_case_provenance(page: Page) -> None:
    headers = ["sku", "商品名称", "类目", "活动价", "成本价", "平台", "月销", "评分", "退货率", "供应商", "交期天数"]
    mapping = {"sku": "sku", "product_name": "商品名称", "category": "类目", "price": "活动价", "cost": "成本价", "channel": "平台", "monthly_sales": "月销", "rating": "评分", "return_rate": "退货率", "supplier": "供应商", "lead_time_days": "交期天数"}
    fields = [{"key": key, "label": label, "required": key in {"sku", "product_name", "price", "cost", "category", "channel", "supplier", "lead_time_days"}, "hint": label} for key, label in [("sku", "SKU"), ("product_name", "商品名称"), ("price", "实际售价"), ("cost", "成本价"), ("category", "类目"), ("channel", "平台/渠道"), ("supplier", "供应商"), ("lead_time_days", "交期天数")]]
    error = {"row": 3, "sku": "WF-2602", "field": "cost", "code": "required", "message": "成本价不能为空", "value": ""}
    datasets = []
    import_bodies = []
    preview = {"upload_id": "a" * 32, "file_name": "winter_products_upload.csv", "pack_id": "apparel", "headers": headers, "sample_rows": [["WF-2601", "轻量短款羽绒服"]], "mapping": mapping, "fields": fields, "required_fields": ["sku", "product_name", "price", "cost", "category", "channel", "supplier", "lead_time_days"], "kind": "product", "kind_label": "商品主数据", "missing_required": [], "mapping_errors": [], "row_count": 3, "valid_count": 2, "invalid_count": 1, "error_count": 1, "quality_score": 66.7, "errors": [error], "preview": [{"row": 2, "status": "valid", "values": {"sku": "WF-2601", "product_name": "轻量短款羽绒服", "price": "399", "cost": "210"}, "errors": []}, {"row": 3, "status": "error", "values": {"sku": "WF-2602", "product_name": "加厚连帽羽绒服", "price": "599", "cost": ""}, "errors": [error]}, {"row": 4, "status": "valid", "values": {"sku": "WF-2603", "product_name": "短款面包羽绒服", "price": "459", "cost": "240"}, "errors": []}]}
    dataset = {"id": "ds_e2e_1", "name": "冬季试点真实数据", "pack_id": "apparel", "file_name": "winter_products_upload.csv", "row_count": 3, "valid_count": 2, "error_count": 1, "quality_score": 66.7, "created_by": "管理员", "created_at": "2026-12-24T19:20:00+00:00", "selection_files": ["dataset_ds_e2e_1_价格表.csv", "dataset_ds_e2e_1_供应商报价.csv"], "kind": "product", "kind_label": "商品主数据", "version": 1, "lineage_id": "ds_e2e_1", "is_latest": True}
    summary = {**_case_summary("selection_dataset_case"), "dataset_id": "ds_e2e_1", "dataset_name": "冬季试点真实数据", "dataset": {"id": "ds_e2e_1", "name": "冬季试点真实数据", "row_count": 3, "valid_count": 2, "quality_score": 66.7, "file_name": "winter_products_upload.csv"}}
    detail = {**summary, "handoff": None, "handoffs": [], "approvals": [], "timeline": [], "comments": [], "reminders": [], "evidence": [], "workflows": []}
    selection_task = {"id": "task_dataset_1", "status": "waiting_confirmation", "workflow_id": "selection_dataset_case", "message": "选品任务已执行"}

    def data_list(route):
        if route.request.method == "GET":
            route.fulfill(status=200, content_type="application/json", body=json.dumps({"datasets": datasets}, ensure_ascii=False))
        else:
            body = json.loads(route.request.post_data or "{}")
            import_bodies.append(body)
            datasets.append(dataset)
            route.fulfill(status=200, content_type="application/json", body=json.dumps({"dataset": dataset}, ensure_ascii=False))

    def start_selection(route):
        assert route.request.url.endswith("/api/data-imports/selection")
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"task": selection_task, "plan": {"skill_id": "selection"}, "dataset": dataset}, ensure_ascii=False))

    page.route(re.compile(r".*/api/data-imports(?:\?.*)?$"), data_list)
    page.route("**/api/data-imports/preview", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(preview, ensure_ascii=False)))
    page.route("**/api/data-imports/selection", start_selection)
    page.route("**/api/cases?scope=*", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps({"cases": [summary], "summary": {"mine": 1, "overdue": 0, "open": 1, "completed": 0, "total": 1}, "role": "operator", "scope": "all"}, ensure_ascii=False)))
    page.route("**/api/cases/selection_dataset_case", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(detail, ensure_ascii=False)))
    page.route("**/api/cases/mentionable-users", lambda route: route.fulfill(status=200, content_type="application/json", body='{"users": []}'))
    sign_in(page, "管理员")
    page.get_by_role("button", name=re.compile("数据接入")).click()
    expect(page.locator(".wb-data-page")).to_be_visible(timeout=20_000)
    expect(page.locator(".data-import-card")).to_be_visible()
    page.locator(".data-import-card input[type=file]").set_input_files({"name": "winter_products_upload.csv", "mimeType": "text/csv", "buffer": "sku,商品名称\nWF-2601,轻量短款羽绒服\n".encode("utf-8")})
    expect(page.locator(".data-mapping")).to_be_visible(timeout=20_000)
    expect(page.locator(".data-error-panel")).to_contain_text("成本价不能为空")
    expect(page.locator(".data-preview-table tbody tr.error")).to_have_count(1)
    expect(page.locator(".data-import-confirm input")).to_have_value("winter_products_upload")
    page.locator("#dataset-name").fill("冬季试点真实数据")
    page.get_by_role("button", name="导入 2 条有效数据", exact=True).click()
    expect(page.get_by_text("已导入「冬季试点真实数据」，2 条有效数据可用于选品", exact=False)).to_be_visible(timeout=20_000)
    expect(page.locator(".data-table tbody tr")).to_have_count(1)
    expect(page.get_by_role("button", name="发起选品", exact=True)).to_have_count(0)
    page.context.clear_cookies()
    sign_in(page, "运营-小张")
    page.get_by_role("button", name=re.compile("数据目录")).click()
    expect(page.locator(".wb-data-page")).to_be_visible(timeout=20_000)
    expect(page.locator(".data-import-card")).to_have_count(0)
    page.get_by_role("button", name="发起选品", exact=True).click()
    expect(page.locator(".ant-modal-title")).to_contain_text("组合数据集发起选品")
    page.get_by_role("button", name="用所选数据集发起选品", exact=True).click()
    expect(page.locator(".case-dataset-card")).to_contain_text("冬季试点真实数据", timeout=20_000)
    expect(page.locator(".case-dataset-card")).to_contain_text("66.7%")
    assert import_bodies and import_bodies[-1]["name"] == "冬季试点真实数据" and import_bodies[-1]["mapping"]["cost"] == "成本价"

def test_admin_lands_on_data_governance_with_access_matrix_and_no_business_nav(page: Page) -> None:
    sign_in(page, "管理员")
    expect(page.locator(".wb-data-page")).to_be_visible(timeout=20_000)
    expect(page.locator(".data-import-card")).to_be_visible()
    expect(page.get_by_role("button", name="我的工作", exact=True)).to_have_count(0)
    expect(page.get_by_role("button", name=re.compile("AI 助理"))).to_have_count(0)
    page.get_by_role("button", name=re.compile("^用户与权限")).click()
    expect(page.get_by_role("heading", name="用户与权限", exact=True)).to_be_visible(timeout=20_000)
    expect(page.locator(".access-role")).to_have_count(4)
    expect(page.locator(".access-permission").first).to_be_visible(timeout=20_000)
    expect(page.locator(".access-permission.core").first).to_be_visible()


def test_boss_navigation_is_oversight_only_and_has_policy_editing(page: Page) -> None:
    sign_in(page, "主决策-王总")
    expect(page.get_by_role("heading", name="我的工作")).to_be_visible(timeout=20_000)
    expect(page.get_by_role("button", name=re.compile("^审批"))).to_be_visible()
    expect(page.get_by_role("button", name=re.compile("^业务策略"))).to_be_visible()
    expect(page.get_by_role("button", name=re.compile("AI 助理"))).to_have_count(0)
    expect(page.get_by_role("button", name=re.compile("上线复盘"))).to_have_count(0)
    expect(page.get_by_role("button", name=re.compile("数据接入"))).to_have_count(0)

def test_admin_batch_deletes_selected_audit_logs_after_confirmation(page: Page) -> None:
    rows = [
        {"id": f"audit_{index}", "org_id": "demo", "user_id": "u_operator", "actor_name": "运营-小张", "action": "selection.confirm", "resource_type": "workflow", "resource_id": f"wf_{index}", "detail": {"n": index}, "request_id": f"req_{index}", "created_at": "2026-12-24T20:00:00+00:00"}
        for index in range(3)
    ]
    deleted_bodies = []
    def audit_list(route):
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"items": rows, "total": len(rows), "org_id": "demo"}, ensure_ascii=False))
    def audit_delete(route):
        body = json.loads(route.request.post_data or "{}")
        deleted_bodies.append(body)
        ids = set(body["ids"])
        rows[:] = [item for item in rows if item["id"] not in ids]
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"deleted": len(ids), "skipped": 0, "requested": len(ids)}))
    page.route("**/api/audit/logs?*", audit_list)
    page.route("**/api/audit/logs/batch-delete", audit_delete)
    sign_in(page, "管理员")
    page.get_by_role("button", name=re.compile("审计日志")).click()
    expect(page.get_by_text("最近动作", exact=True)).to_be_visible(timeout=20_000)
    expect(page.locator(".ant-table-tbody tr.ant-table-row")).to_have_count(3)
    checks = page.locator(".ant-table-tbody .ant-table-selection-column input[type=checkbox]")
    checks.nth(0).check(); checks.nth(1).check()
    expect(page.get_by_role("button", name="批量删除所选（2）", exact=True)).to_be_enabled()
    page.get_by_role("button", name="批量删除所选（2）", exact=True).click()
    expect(page.locator(".ant-popconfirm-title")).to_contain_text("删除选中的 2 条审计日志")
    page.get_by_role("button", name="批量删除", exact=True).click()
    expect(page.get_by_text("已删除 2 条审计日志", exact=False)).to_be_visible(timeout=20_000)
    expect(page.locator(".ant-table-tbody tr.ant-table-row")).to_have_count(1)
    assert deleted_bodies and set(deleted_bodies[-1]["ids"]) == {"audit_0", "audit_1"}
