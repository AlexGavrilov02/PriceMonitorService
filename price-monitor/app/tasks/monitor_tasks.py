import redis
import json
from datetime import datetime
from typing import Optional

import aiohttp
import asyncio

from app.celery_config import celery_app
from app.config import get_settings
from app.models.database import (
    ProductMonitor, PriceHistory, User, Notification, async_session, Base
)
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload

settings = get_settings()


def get_redis_client():
    return redis.from_url(settings.redis_url, decode_responses=True)


@celery_app.task(name="app.tasks.monitor_tasks.check_single_price")
def check_single_price(product_id: int):
    async def _check():
        async with async_session() as session:
            stmt = select(ProductMonitor).where(
                ProductMonitor.id == product_id,
                ProductMonitor.active == True
            ).options(selectinload(ProductMonitor.user))
            result = await session.execute(stmt)
            monitor = result.scalar_one_or_none()

            if not monitor:
                return {"status": "not_found", "product_id": product_id}

            cache_key = f"price:{product_id}"
            redis_client = get_redis_client()
            cached_price = redis_client.get(cache_key)

            if cached_price:
                current_price = float(cached_price)
                is_below_target = current_price < monitor.target_price
                await _save_notification(session, monitor, current_price, is_below_target, cached=True)
                await session.commit()
                return {"status": "cached", "price": current_price}

            try:
                async with aiohttp.ClientSession() as http_session:
                    url = f"{settings.external_price_api_url}/{monitor.product_url.split('/')[-1]}"
                    async with http_session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                        if resp.status == 200:
                            data = await resp.json()
                            current_price = float(data.get("price", data.get("current_price", 0)))
                        else:
                            current_price = None
            except Exception as e:
                return {"status": "error", "product_id": product_id, "error": str(e)}

            if current_price is None:
                return {"status": "no_data", "product_id": product_id}

            redis_client.setex(cache_key, 300, str(current_price))

            price_history = PriceHistory(
                product_monitor_id=monitor.id,
                price=current_price,
                currency=monitor.currency,
                timestamp=datetime.utcnow(),
                source="external_api"
            )
            session.add(price_history)

            is_below_target = current_price < monitor.target_price
            await _save_notification(session, monitor, current_price, is_below_target, cached=False)

            if is_below_target:
                monitor.updated_at = datetime.utcnow()

            await session.commit()
            return {"status": "checked", "price": current_price, "below_target": is_below_target}

    return asyncio.run(_check())


@celery_app.task(name="app.tasks.monitor_tasks.check_all_prices")
def check_all_prices():
    async def _check_all():
        async with async_session() as session:
            stmt = select(ProductMonitor).where(
                ProductMonitor.active == True
            ).options(selectinload(ProductMonitor.user))
            result = await session.execute(stmt)
            monitors = result.scalars().all()

            results = []
            for monitor in monitors:
                cache_key = f"price:{monitor.id}"
                redis_client = get_redis_client()
                cached = redis_client.get(cache_key)

                if cached:
                    current_price = float(cached)
                else:
                    try:
                        async with aiohttp.ClientSession() as http_session:
                            url = f"{settings.external_price_api_url}/{monitor.product_url.split('/')[-1]}"
                            async with http_session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                                if resp.status == 200:
                                    data = await resp.json()
                                    current_price = float(data.get("price", data.get("current_price", 0)))
                                else:
                                    current_price = None
                    except Exception:
                        current_price = None

                if current_price is not None:
                    redis_client.setex(cache_key, 300, str(current_price))
                    price_history = PriceHistory(
                        product_monitor_id=monitor.id,
                        price=current_price,
                        currency=monitor.currency,
                        timestamp=datetime.utcnow(),
                        source="external_api"
                    )
                    session.add(price_history)

                    is_below_target = current_price < monitor.target_price
                    await _save_notification(session, monitor, current_price, is_below_target, cached=(cached is not None))
                    await session.commit()
                    results.append({
                        "product_id": monitor.id,
                        "price": current_price,
                        "below_target": is_below_target
                    })

            return results

    return asyncio.run(_check_all())


async def _save_notification(session, monitor, price, is_below_target, cached=False):
    if is_below_target:
        notification = Notification(
            user_id=monitor.user_id,
            product_monitor_id=monitor.id,
            notification_type="price_drop",
            status="pending",
            channel="email",
            created_at=datetime.utcnow()
        )
        session.add(notification)


@celery_app.task(name="app.tasks.monitor_tasks.send_notification")
def send_notification(notification_id: int):
    from app.services.notification_service import NotificationService

    async def _send():
        async with async_session() as session:
            stmt = select(Notification).where(Notification.id == notification_id)
            result = await session.execute(stmt)
            notification = result.scalar_one_or_none()

            if not notification:
                return {"status": "not_found"}

            service = NotificationService()
            try:
                await service.send_email_notification(notification)
                notification.status = "sent"
                await session.commit()
                return {"status": "sent"}
            except Exception as e:
                notification.status = "failed"
                await session.commit()
                return {"status": "error", "error": str(e)}

    return asyncio.run(_send())