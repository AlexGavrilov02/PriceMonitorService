from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import Optional

from app.models.database import ProductMonitor, User, PriceHistory, async_session, Notification
from app.schemas.requests import WebhookPaymentPayload, WebhookExternalPricePayload
from app.services.cache_service import cache_service
from app.tasks.monitor_tasks import check_single_price

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])


async def get_db():
    async with async_session() as session:
        yield session


@router.post("/payment")
async def handle_payment_webhook(payload: WebhookPaymentPayload, db: AsyncSession = Depends(get_db)):
    stmt = select(ProductMonitor).where(ProductMonitor.id == payload.subscription_id)
    result = await db.execute(stmt)
    monitor = result.scalar_one_or_none()

    if not monitor:
        raise HTTPException(status_code=404, detail="Subscription not found")

    if payload.payment_status == "completed":
        monitor.active = True
    elif payload.payment_status in ["refunded", "cancelled"]:
        monitor.active = False

    await db.commit()

    return {"status": "processed", "subscription_id": payload.subscription_id, "active": monitor.active}


@router.post("/external-price")
async def handle_external_price(payload: WebhookExternalPricePayload, db: AsyncSession = Depends(get_db)):
    stmt = select(ProductMonitor).where(
        ProductMonitor.id == payload.product_id,
        ProductMonitor.active == True
    ) if payload.product_id else select(ProductMonitor).where(
        ProductMonitor.product_url == payload.product_url,
        ProductMonitor.active == True
    )

    result = await db.execute(stmt)
    monitor = result.scalar_one_or_none()

    if not monitor:
        raise HTTPException(status_code=404, detail="Product monitor not found")

    cache_service.set_price(monitor.id, payload.current_price)

    price_history = PriceHistory(
        product_monitor_id=monitor.id,
        price=payload.current_price,
        currency=payload.currency or monitor.currency,
        source=payload.source,
    )
    db.add(price_history)

    if payload.current_price < monitor.target_price:
        notification = Notification(
            user_id=monitor.user_id,
            product_monitor_id=monitor.id,
            notification_type="price_drop",
            status="pending",
            channel="email",
        )
        db.add(notification)

    await db.commit()

    return {"status": "processed", "product_id": monitor.id, "current_price": payload.current_price}


@router.post("/trigger-check/{product_id}")
async def trigger_manual_check(product_id: int, db: AsyncSession = Depends(get_db)):
    stmt = select(ProductMonitor).where(ProductMonitor.id == product_id)
    result = await db.execute(stmt)
    monitor = result.scalar_one_or_none()

    if not monitor:
        raise HTTPException(status_code=404, detail="Product monitor not found")

    check_single_price.delay(product_id)

    return {"status": "check_initiated", "product_id": product_id}