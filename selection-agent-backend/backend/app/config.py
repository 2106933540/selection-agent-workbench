"""全局配置：所有路径与运行参数集中管理，适配内网/NAS 部署。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/config.py -> backend/
BACKEND_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BACKEND_DIR / "app" / "data"
SAMPLE_DIR = DATA_DIR / "samples"
KNOWLEDGE_DIR = DATA_DIR / "knowledge"
SCENARIO_FILE = BACKEND_DIR / "app" / "scenario.json"
RULE_FILE = BACKEND_DIR / "app" / "rules" / "selection_rules.json"
CHANNEL_FILE = BACKEND_DIR / "app" / "rules" / "channel_benchmarks.json"
RUNS_DIR = BACKEND_DIR / "runs"
DEMO_DB_PATH = DATA_DIR / "selection_demo.db"
DEFAULT_DATABASE_URL = f"sqlite:///{DEMO_DB_PATH.as_posix()}"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    llm_mode: str = "mock"  # mock | deepseek
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com"
    model_name: str = "deepseek-chat"

    # 本机演示默认启用登录；测试通过 AUTH_DISABLED=1 使用本地测试身份。
    # 生产环境必须使用 SSO/OIDC，并替换 auth_secret。
    environment: str = "development"  # development | production
    auth_mode: str = "local"  # local | proxy（由 oauth2-proxy / OIDC 网关终止 SSO）
    auth_disabled: bool = False
    auth_secret: str = "dev-only-change-me"
    auth_demo_enabled: bool = True
    auth_proxy_secret: str = ""
    auth_proxy_login_url: str = "/oauth2/start?rd=/"
    auth_proxy_logout_url: str = "/oauth2/sign_out"
    auth_team_json: str = ""

    # 主决策 SLA：后台定期扫描待审批/未接手交接/未处理催办，生成幂等升级提醒。
    auto_escalation_enabled: bool = True
    escalation_interval_minutes: int = 15
    approval_sla_hours: float = 24.0
    handoff_sla_hours: float = 48.0
    reminder_sla_hours: float = 24.0

    # 平台库：审计、队列、调度租约、Copilot 会话记忆等跨进程状态。
    # 默认 SQLite，生产可设置 PLATFORM_DATABASE_URL=postgresql+psycopg://...
    platform_database_url: str = f"sqlite:///{(RUNS_DIR / 'platform.sqlite3').as_posix()}"
    # inline：兼容本地演示；external：由 app.scheduler + app.worker 独立进程运行；off：关闭
    sla_scheduler_mode: str = "inline"
    worker_poll_seconds: float = 2.0
    competitor_monitor_enabled: bool = True
    competitor_monitor_interval_minutes: int = 1440
    automation_enabled: bool = True
    automation_interval_minutes: int = 1440

    # OpenTelemetry：默认关闭；设置 OTEL_ENABLED=1 后输出 OTLP 或控制台 span
    otel_enabled: bool = False
    otel_service_name: str = "selection-agent-backend"
    otel_exporter_otlp_endpoint: str = ""
    log_json: bool = True

    # 数据接入：文件 / 只读数据库并行支持
    database_url: str = DEFAULT_DATABASE_URL
    db_row_limit: int = 5000
    db_read_only: bool = True
    upload_max_mb: int = 10
    dataset_upload_retention_hours: int = 24

    reference_now: str = "2026-12-14 18:00:00"
    max_agent_steps: int = 18
    max_consecutive_failures: int = 3
    llm_timeout_seconds: int = 30
    llm_max_retry: int = 1
    # 成本估算：按本机配置的每百万 token 单价计算，不写死供应商价格
    llm_input_price_per_million: float = 0.0
    llm_output_price_per_million: float = 0.0
    llm_price_currency: str = "USD"
    listing_rules_path: str = ""
    # 外接连接器：默认关闭；配置后由本机主动调用，不会自动改写业务规则
    publish_webhook_url: str = ""
    customer_feed_url: str = ""
    competitor_feed_url: str = ""
    integration_token: str = ""
    integration_timeout_seconds: int = 10

    @property
    def clock(self) -> datetime:
        """演示时钟，保证 demo 与测试结果可复现。"""
        return datetime.strptime(self.reference_now, "%Y-%m-%d %H:%M:%S")


settings = Settings()
