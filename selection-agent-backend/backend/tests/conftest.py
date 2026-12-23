"""测试隔离：每个测试使用独立的工作流数据库，避免污染本机 runs。"""

from __future__ import annotations

import os

os.environ.setdefault("AUTH_DISABLED", "1")
os.environ.setdefault("AUTO_ESCALATION_ENABLED", "0")

import pytest


@pytest.fixture(autouse=True)
def isolate_workflow_database(tmp_path, monkeypatch):
    monkeypatch.setattr("app.workflows.store.WORKFLOW_DB", tmp_path / "workflows.sqlite3")
    monkeypatch.setattr("app.workspace_store.LEGACY_STORE_PATH", tmp_path / "ops_workspace.json")
    monkeypatch.setattr("app.copilot_memory.MEMORY_DB", tmp_path / "copilot.sqlite3")
