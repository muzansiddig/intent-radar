import os
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_database_url() -> str:
    # Support standard Vercel/Neon PostgreSQL env vars automatically if DATABASE_URL isn't set
    for env_key in ("DATABASE_URL", "POSTGRES_URL", "POSTGRES_PRISMA_URL"):
        val = os.environ.get(env_key, "").strip()
        if val:
            return val
    # Vercel Serverless Functions have a read-only filesystem except /tmp
    if os.environ.get("VERCEL"):
        return "sqlite:////tmp/intent_intelligence.db"
    return "sqlite:///./intent_intelligence.db"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "IntentRadar — Purchase Intent & Propensity Intelligence System"
    environment: str = "development"  # development | staging | production
    database_url: str = _default_database_url()
    redis_url: str = "redis://localhost:6379/0"

    # API Security & Rate Limiting
    api_auth_key: str = ""  # Required when environment=production; accepted via X-API-Key or Bearer
    rate_limit_enabled: bool = True
    rate_limit_default_per_min: int = 120
    rate_limit_expensive_per_min: int = 15

    # Hybrid AI layer (LLM Judge; keys strictly from environment variables, never hardcoded)
    llm_provider: str = "auto"  # openai | gemini | ollama | auto | disabled
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.0-flash"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b"
    llm_timeout_seconds: float = 8.0
    ollama_timeout_seconds: float = 45.0
    vercel_pipeline_timeout_seconds: float = 22.0

    # Web Crawling & Browser Automation
    enable_crawl4ai: bool = True
    enable_browser_use: bool = False
    user_agent: str = "IntentRadarResearchBot/1.0 (+https://intentradar.local/bot-policy)"
    max_external_response_bytes: int = 2_000_000

    # Optional Connector Auth Credentials (never logged)
    reddit_client_id: str = ""
    reddit_client_secret: str = ""
    github_token: str = ""

    # CORS (explicit allow-list, no wildcard + credentials)
    cors_origins: str = (
        "http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:5175,http://127.0.0.1:5175"
    )

    # Discovery & Daily Budget Guardrails (configurable)
    default_max_pages: int = 20
    default_max_cost_usd: float = 0.50
    default_max_attempts: int = 3
    daily_max_queries: int = 50
    daily_max_pages: int = 200
    daily_max_cost_usd: float = 1.00
    rejected_retention_days: int = 30

    # Search Providers (SearXNG local Docker + optional official web search API)
    searxng_base_url: str = "http://127.0.0.1:8888"
    searxng_enabled: bool = True
    fallback_search_api_url: str = ""
    fallback_search_api_key: str = ""
    per_domain_delay_seconds: float = 1.0

    # Worker settings
    worker_poll_interval_seconds: float = 5.0
    worker_schedule_interval_hours: int = 24
    worker_heartbeat_stale_seconds: int = 120

    # Active Qualification thresholds (configurable; high priority requires BOTH Intent & Fit)
    high_priority_threshold: float = 70.0
    high_fit_threshold: float = 60.0
    verify_threshold: float = 55.0

    # Observability
    mlflow_tracking_uri: str = ""
    otel_exporter_otlp_endpoint: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
