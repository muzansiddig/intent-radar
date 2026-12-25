import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select

from app.config import get_settings
from app.database import SessionLocal, init_db
from app.middleware import (
    APIAuthAndRateLimitMiddleware,
    enforce_startup_security_policy,
    get_rate_limiter,
)
from app.models import ProductProfile
from app.routers import analytics, discovery, feedback, jobs, leads, products

settings = get_settings()


def _seed_default_product() -> None:
    """Seed one realistic bilingual B2B SaaS product profile on first boot so the
    user can run the 100-signal evaluation benchmark or live discovery immediately."""
    db = SessionLocal()
    try:
        existing = db.execute(select(ProductProfile).limit(1)).scalar_one_or_none()
        if existing:
            return
        default_product = ProductProfile(
            name="PulseCRM Pro — B2B Revenue & Pipeline Platform",
            category="B2B CRM",
            description="Modern B2B CRM and revenue pipeline platform built for fast-growing 15-200 person sales teams with Arabic & English support.",
            problem_solved="Replaces slow legacy CRMs and broken spreadsheets, stopping lead leakage, manual pipeline tracking, and expensive renewal hikes.",
            target_industries=[
                "SaaS",
                "Logistics",
                "FinTech",
                "Biotech",
                "Consulting",
                "Energy",
                "Agency",
                "Industrial",
                "Healthcare",
                "لوجستية",
                "تقنية",
                "صناعات",
            ],
            target_company_sizes=["15-50", "50-200", "20", "25", "30", "40", "50", "80", "120"],
            target_roles=[
                "VP of Sales",
                "Head of RevOps",
                "COO",
                "CTO",
                "Founder",
                "Sales Director",
                "Operations Manager",
                "Sales Ops",
                "مدير المبيعات",
                "مؤسس",
            ],
            competitors=[
                "Salesforce",
                "HubSpot",
                "Zoho",
                "Pipedrive",
                "Dynamics 365",
                "Monday CRM",
                "Close",
            ],
            intent_keywords=[
                "CRM",
                "B2B CRM",
                "sales pipeline",
                "lead scoring",
                "CRM alternative",
                "إدارة عملاء",
                "إدارة المبيعات",
                "برنامج إدارة الشركات",
                "نظام CRM",
            ],
            negative_keywords=[
                "university assignment",
                "job seeker",
                "my resume",
                "sponsored post",
            ],
            high_priority_threshold=80.0,
            verify_threshold=60.0,
            recency_window_days=45,
        )
        db.add(default_product)
        db.commit()
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    enforce_startup_security_policy()
    init_db()
    yield


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description=(
        "Autonomous Purchase Intent & Propensity Intelligence System. "
        "Separates Research Agent (LangGraph + Crawl4AI), Qualification & Evidence Verification, "
        "Separated Buyer Scoring Engine (Intent / Fit / Purchase Probability), "
        "Active Qualification, Selective Enrichment, and ML Feedback Learning."
    ),
    lifespan=lifespan,
)

app.add_middleware(APIAuthAndRateLimitMiddleware)

allowed_origins = [
    o.strip() for o in settings.cors_origins.split(",") if o.strip() and o.strip() != "*"
]
for vercel_env in ("VERCEL_URL", "VERCEL_BRANCH_URL", "VERCEL_PROJECT_PRODUCTION_URL"):
    host = os.environ.get(vercel_env, "").strip()
    if host:
        origin = host if host.startswith("http") else f"https://{host}"
        if origin not in allowed_origins:
            allowed_origins.append(origin)
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-API-Key"],
)

app.include_router(products.router)
app.include_router(discovery.router)
app.include_router(leads.router)
app.include_router(feedback.router)
app.include_router(analytics.router)
app.include_router(jobs.router)


@app.get("/health")
def health():
    from sqlalchemy import text

    from app.agents.qualification_agent import get_active_llm_provider
    from app.connectors.registry import ENABLED_SOURCE_IDS
    from app.worker_service import get_worker_status

    db_backend = (
        "postgresql"
        if settings.database_url.startswith(("postgresql", "postgres://"))
        else "sqlite"
    )
    db_connected = False
    worker_info: dict = {"online": False, "last_seen_at": None}
    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
        db_connected = True
        worker_info = get_worker_status(db)
    except Exception:
        db_connected = False
    finally:
        db.close()

    return {
        "status": "ok" if db_connected else "degraded",
        "service": "intent-radar-backend",
        "environment": settings.environment,
        "db_backend": db_backend,
        "db_connected": db_connected,
        "auth_enabled": bool(settings.api_auth_key.strip()),
        "rate_limit_enabled": settings.rate_limit_enabled,
        "rate_limiter_backend": get_rate_limiter().backend_name,
        "llm_provider": get_active_llm_provider(),
        "enabled_sources": sorted(ENABLED_SOURCE_IDS),
        "worker_online": worker_info.get("online", False),
        "worker_last_seen_at": worker_info.get("last_seen_at"),
    }
