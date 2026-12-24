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
    from app import platform_db
    from app.config import settings
    monkeypatch.setattr(settings, "platform_database_url", f"sqlite:///{(tmp_path / 'platform.sqlite3').as_posix()}")
    platform_db.reset_engine()
    platform_db.create_all()
    yield
    platform_db.reset_engine()
