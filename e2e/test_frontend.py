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
    expect(page.get_by_role("heading", name="登录工作台")).to_be_visible(timeout=20_000)
    page.locator(".auth-demo-item").filter(has_text=display_name).click()
    # Ant Design 会在两个中文字符间插入视觉间距，按按钮结构选择更稳定。
    page.locator(".auth-card button.ant-btn-primary").click()


def test_login_exposes_demo_roles_and_theme_persists(page: Page) -> None:
    page.goto("/")
    expect(page.get_by_role("heading", name="登录工作台")).to_be_visible(timeout=20_000)
    expect(page.locator(".auth-demo-item")).to_have_count(6)

    page.get_by_role("radio", name=re.compile("暮紫")).click()
    expect(page.locator("html")).to_have_attribute("data-theme", "violet")
    assert page.evaluate("() => localStorage.getItem('ops-agent.theme-color.v1')") == "violet"

    page.reload()
    expect(page.get_by_role("heading", name="登录工作台")).to_be_visible(timeout=20_000)
    expect(page.locator("html")).to_have_attribute("data-theme", "violet")
    expect(page.get_by_role("radio", name=re.compile("暮紫"))).to_have_attribute("aria-checked", "true")


def test_operator_lands_in_role_scoped_workbench(page: Page) -> None:
    sign_in(page, "运营-小张")
    expect(page.get_by_role("button", name="开始一次选品分析", exact=True)).to_be_visible(timeout=20_000)
    expect(page.get_by_text("运营工作台", exact=False).first).to_be_visible()
    expect(page.get_by_text("管理总览", exact=True)).to_have_count(0)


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
    expect(page.get_by_text("按组织隔离 · 仅主决策和管理员可读", exact=False)).to_be_visible()


def test_manager_overview_cards_and_lazy_views(page: Page) -> None:
    sign_in(page, "主决策-王总")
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
    expect(page.get_by_role("heading", name="登录工作台")).to_be_visible(timeout=20_000)
    assert not any(Path(url.split("?")[0]).name.startswith("App-") for url in requests), "登录页不应加载工作台 App chunk"

    sign_in(page, "主决策-王总")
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
