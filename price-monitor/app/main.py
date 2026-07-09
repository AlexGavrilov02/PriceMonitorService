from fastapi import FastAPI, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.config import get_settings
from app.models.database import async_session, User, ProductMonitor, init_db
from app.api.products import router as products_router
from app.webhooks.handlers import router as webhooks_router
from app.schemas.requests import HealthResponse
from app.services.cache_service import cache_service

app = FastAPI(
    title="Price Monitor Service",
    description="Сервис мониторинга цен и уведомлений",
    version="1.0.0",
)

app.include_router(products_router)
app.include_router(webhooks_router)


@app.on_event("startup")
async def startup():
    await init_db()


@app.get("/health", response_model=HealthResponse)
async def health_check():
    db_status = "ok"
    redis_status = "error" if not cache_service.check_health() else "ok"

    return HealthResponse(
        status="healthy" if db_status == "ok" and redis_status == "ok" else "degraded",
        database=db_status,
        redis=redis_status,
    )


@app.get("/")
async def root():
    return {
        "service": "Price Monitor Service",
        "version": "1.0.0",
        "docs": "/docs",
    }