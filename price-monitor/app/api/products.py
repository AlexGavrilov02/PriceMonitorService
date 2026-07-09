from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc
from typing import List, Optional
from datetime import datetime

from app.models.database import ProductMonitor, User, PriceHistory, async_session, Notification
from app.schemas.requests import ProductCreate, ProductResponse, PriceCheckResponse, NotificationResponse
from app.services.cache_service import cache_service
from app.tasks.monitor_tasks import check_single_price
from app.celery_config import celery_app

router = APIRouter(prefix="/api/products", tags=["products"])


async def get_db():
    async with async_session() as session:
        yield session


@router.post("", response_model=ProductResponse)
async def create_product_monitor(data: ProductCreate, db: AsyncSession = Depends(get_db)):
    user_stmt = select(User).where(User.email == data.email)
    result = await db.execute(user_stmt)
    user = result.scalar_one_or_none()

    if not user:
        user = User(email=data.email, telegram_id=data.telegram_id)
        db.add(user)
        await db.commit()
        await db.refresh(user)

    existing = select(ProductMonitor).where(
        ProductMonitor.user_id == user.id,
        ProductMonitor.product_url == data.product_url,
        ProductMonitor.active == True
    )
    existing_result = await db.execute(existing)
    if existing_result.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Monitoring already exists for this product")

    monitor = ProductMonitor(
        user_id=user.id,
        product_url=data.product_url,
        product_name=data.product_name or data.product_url.split("/")[-1],
        target_price=data.target_price,
        currency=data.currency or "USD",
        active=True,
    )
    db.add(monitor)
    await db.commit()
    await db.refresh(monitor)

    check_single_price.delay(monitor.id)

    return ProductResponse(
        id=monitor.id,
        product_url=monitor.product_url,
        product_name=monitor.product_name,
        target_price=monitor.target_price,
        currency=monitor.currency,
        active=monitor.active,
        created_at=monitor.created_at,
    )


@router.get("", response_model=List[ProductResponse])
async def get_products(db: AsyncSession = Depends(get_db), user_email: Optional[str] = None):
    if user_email:
        user_stmt = select(User).where(User.email == user_email)
        result = await db.execute(user_stmt)
        user = result.scalar_one_or_none()
        if not user:
            return []
        stmt = select(ProductMonitor).where(
            ProductMonitor.user_id == user.id,
            ProductMonitor.active == True
        ).order_by(desc(ProductMonitor.created_at))
    else:
        stmt = select(ProductMonitor).where(
            ProductMonitor.active == True
        ).order_by(desc(ProductMonitor.created_at))

    result = await db.execute(stmt)
    monitors = result.scalars().all()

    return [
        ProductResponse(
            id=m.id,
            product_url=m.product_url,
            product_name=m.product_name,
            target_price=m.target_price,
            currency=m.currency,
            active=m.active,
            created_at=m.created_at,
        )
        for m in monitors
    ]


@router.delete("/{product_id}")
async def delete_product_monitor(product_id: int, db: AsyncSession = Depends(get_db)):
    stmt = select(ProductMonitor).where(ProductMonitor.id == product_id)
    result = await db.execute(stmt)
    monitor = result.scalar_one_or_none()

    if not monitor:
        raise HTTPException(status_code=404, detail="Product monitor not found")

    monitor.active = False
    await db.commit()

    cache_service.delete_price(product_id)
    cache_service.delete_product_data(product_id)

    return {"status": "deleted", "product_id": product_id}


@router.get("/{product_id}/history", response_model=List[dict])
async def get_price_history(product_id: int, limit: int = 100, db: AsyncSession = Depends(get_db)):
    stmt = select(PriceHistory).where(
        PriceHistory.product_monitor_id == product_id
    ).order_by(desc(PriceHistory.timestamp)).limit(limit)

    result = await db.execute(stmt)
    history = result.scalars().all()

    return [
        {
            "price": h.price,
            "currency": h.currency,
            "timestamp": h.timestamp,
            "source": h.source,
        }
        for h in history
    ]


@router.get("/{product_id}/price", response_model=PriceCheckResponse)
async def get_current_price(product_id: int, db: AsyncSession = Depends(get_db)):
    cached_price = cache_service.get_price(product_id)

    if cached_price:
        monitor_stmt = select(ProductMonitor).where(ProductMonitor.id == product_id)
        monitor_result = await db.execute(monitor_stmt)
        monitor = monitor_result.scalar_one_or_none()

        if not monitor:
            raise HTTPException(status_code=404, detail="Product monitor not found")

        return PriceCheckResponse(
            product_id=product_id,
            current_price=cached_price,
            currency=monitor.currency,
            is_below_target=cached_price < monitor.target_price,
            cached=True,
            checked_at=datetime.utcnow(),
        )

    check_single_price.delay(product_id)

    raise HTTPException(status_code=202, detail="Price check initiated. Check back later.")


@router.get("/{product_id}/notifications", response_model=List[NotificationResponse])
async def get_notifications(product_id: int, db: AsyncSession = Depends(get_db)):
    stmt = select(Notification).where(
        Notification.product_monitor_id == product_id
    ).order_by(desc(Notification.created_at))

    result = await db.execute(stmt)
    notifications = result.scalars().all()

    return [
        NotificationResponse(
            id=n.id,
            notification_type=n.notification_type,
            status=n.status,
            channel=n.channel,
            created_at=n.created_at,
        )
        for n in notifications
    ]