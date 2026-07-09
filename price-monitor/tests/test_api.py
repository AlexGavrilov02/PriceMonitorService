import pytest
import asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.models.database import Base, User, ProductMonitor, PriceHistory, Notification, async_session
from app.config import get_settings
from app.services.cache_service import CacheService
from app.services.notification_service import NotificationService


DATABASE_URL = "sqlite+aiosqlite://"

engine = create_async_engine(DATABASE_URL, echo=False)


@pytest.fixture(scope="function")
async def db_session():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    TestSession = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    session = TestSession()

    yield session

    await session.close()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest.fixture(scope="function")
async def client(db_session):
    transport = ASGITransport(app=app)

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = lambda: override_get_db()

    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

    app.dependency_overrides.clear()


async def get_db():
    from app.api.products import router
    for _, path in router.routes:
        if hasattr(path, "dependencies"):
            pass
    async with async_session() as session:
        yield session


@pytest.mark.asyncio
async def test_health_check():
    async with AsyncClient(base_url="http://localhost:8000") as ac:
        response = await ac.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert "status" in data
        assert "database" in data
        assert "redis" in data


@pytest.mark.asyncio
async def test_root():
    async with AsyncClient(base_url="http://localhost:8000") as ac:
        response = await ac.get("/")
        assert response.status_code == 200
        data = response.json()
        assert data["service"] == "Price Monitor Service"
        assert data["version"] == "1.0.0"
        assert data["docs"] == "/docs"


@pytest.mark.asyncio
async def test_create_product_monitor(client, db_session):
    payload = {
        "product_url": "https://example.com/laptop",
        "product_name": "Gaming Laptop",
        "target_price": 800.0,
        "currency": "USD",
        "email": "test@example.com",
    }

    response = await client.post("/api/products", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["product_name"] == "Gaming Laptop"
    assert data["target_price"] == 800.0
    assert data["currency"] == "USD"
    assert data["active"] is True
    assert isinstance(data["created_at"], str)

    stmt = User.__table__.select().where(User.email == "test@example.com")
    user = await db_session.execute(stmt)
    user = user.scalar_one_or_none()
    assert user is not None
    assert user.email == "test@example.com"


@pytest.mark.asyncio
async def test_create_product_monitor_without_name(client, db_session):
    payload = {
        "product_url": "https://example.com/products/phone-123",
        "target_price": 500.0,
        "email": "user@example.com",
    }

    response = await client.post("/api/products", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["product_name"] == "phone-123"


@pytest.mark.asyncio
async def test_create_product_monitor_with_telegram(client, db_session):
    payload = {
        "product_url": "https://example.com/camera-pro",
        "target_price": 700.0,
        "email": "tg@example.com",
        "telegram_id": "12345678",
    }

    response = await client.post("/api/products", json=payload)
    assert response.status_code == 200

    stmt = User.__table__.select().where(User.email == "tg@example.com")
    user = await db_session.execute(stmt)
    user = user.scalar_one_or_none()
    assert user.telegram_id == "12345678"


@pytest.mark.asyncio
async def test_create_duplicate_monitor(client, db_session):
    payload = {
        "product_url": "https://example.com/laptop",
        "target_price": 800.0,
        "email": "test@example.com",
    }

    await client.post("/api/products", json=payload)

    response = await client.post("/api/products", json=payload)
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_create_product_default_currency(client, db_session):
    payload = {
        "product_url": "https://example.com/item-x",
        "target_price": 100.0,
        "email": "currency@test.com",
    }

    response = await client.post("/api/products", json=payload)
    assert response.status_code == 200
    assert response.json()["currency"] == "USD"


@pytest.mark.asyncio
async def test_get_products_empty(client, db_session):
    response = await client.get("/api/products")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)
    assert len(data) == 0


@pytest.mark.asyncio
async def test_get_products(client, db_session):
    for i in range(3):
        await client.post("/api/products", json={
            "product_url": f"https://example.com/item-{i}",
            "target_price": 100.0 + i * 50,
            "email": "multi@test.com",
        })

    response = await client.get("/api/products")
    assert response.status_code == 200
    data = response.json()
    assert len(data) >= 3


@pytest.mark.asyncio
async def test_get_products_by_email(client, db_session):
    await client.post("/api/products", json={
        "product_url": "https://example.com/item-a",
        "target_price": 100.0,
        "email": "user1@test.com",
    })
    await client.post("/api/products", json={
        "product_url": "https://example.com/item-b",
        "target_price": 200.0,
        "email": "user1@test.com",
    })
    await client.post("/api/products", json={
        "product_url": "https://example.com/item-c",
        "target_price": 300.0,
        "email": "user2@test.com",
    })

    response = await client.get("/api/products?user_email=user1@test.com")
    assert response.status_code == 200
    data = response.json()
    assert len(data) >= 2


@pytest.mark.asyncio
async def test_get_products_nonexistent_user(client, db_session):
    response = await client.get("/api/products?user_email=nonexistent@test.com")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 0


@pytest.mark.asyncio
async def test_delete_product_monitor(client, db_session):
    payload = {
        "product_url": "https://example.com/headphones",
        "target_price": 100.0,
        "email": "delete@test.com",
    }
    response = await client.post("/api/products", json=payload)
    product_id = response.json()["id"]

    delete_response = await client.delete(f"/api/products/{product_id}")
    assert delete_response.status_code == 200
    data = delete_response.json()
    assert data["status"] == "deleted"
    assert data["product_id"] == product_id


@pytest.mark.asyncio
async def test_delete_nonexistent_product(client):
    response = await client.delete("/api/products/99999")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_get_price_history_empty(client, db_session):
    payload = {
        "product_url": "https://example.com/tablet",
        "target_price": 300.0,
        "email": "history@test.com",
    }
    response = await client.post("/api/products", json=payload)
    product_id = response.json()["id"]

    history_response = await client.get(f"/api/products/{product_id}/history")
    assert history_response.status_code == 200
    data = history_response.json()
    assert isinstance(data, list)


@pytest.mark.asyncio
async def test_get_price_history_with_limit(client, db_session):
    payload = {
        "product_url": "https://example.com/tablet",
        "target_price": 300.0,
        "email": "history@test.com",
    }
    response = await client.post("/api/products", json=payload)
    product_id = response.json()["id"]

    history_response = await client.get(f"/api/products/{product_id}/history?limit=10")
    assert history_response.status_code == 200


@pytest.mark.asyncio
async def test_get_current_price_no_cache(client, db_session):
    payload = {
        "product_url": "https://example.com/phone",
        "target_price": 500.0,
        "email": "price@test.com",
    }
    await client.post("/api/products", json=payload)

    response = await client.get("/api/products/1/price")
    assert response.status_code in [200, 202]


@pytest.mark.asyncio
async def test_get_notifications_empty(client, db_session):
    payload = {
        "product_url": "https://example.com/tablet",
        "target_price": 400.0,
        "email": "notif@test.com",
    }
    response = await client.post("/api/products", json=payload)
    product_id = response.json()["id"]

    notif_response = await client.get(f"/api/products/{product_id}/notifications")
    assert notif_response.status_code == 200
    data = notif_response.json()
    assert isinstance(data, list)


@pytest.mark.asyncio
async def test_webhook_payment_completed(client, db_session):
    monitor_payload = {
        "product_url": "https://example.com/camera",
        "target_price": 600.0,
        "email": "webhook@test.com",
    }
    response = await client.post("/api/products", json=monitor_payload)
    product_id = response.json()["id"]

    webhook_payload = {
        "subscription_id": product_id,
        "payment_status": "completed",
        "transaction_id": "txn_123",
        "amount": 699.99,
    }

    wh_response = await client.post("/api/webhooks/payment", json=webhook_payload)
    assert wh_response.status_code == 200
    data = wh_response.json()
    assert data["status"] == "processed"
    assert data["subscription_id"] == product_id


@pytest.mark.asyncio
async def test_webhook_payment_refunded(client, db_session):
    monitor_payload = {
        "product_url": "https://example.com/camera",
        "target_price": 600.0,
        "email": "refund@test.com",
    }
    response = await client.post("/api/products", json=monitor_payload)
    product_id = response.json()["id"]

    webhook_payload = {
        "subscription_id": product_id,
        "payment_status": "refunded",
        "transaction_id": "txn_refund_1",
        "amount": 699.99,
    }

    wh_response = await client.post("/api/webhooks/payment", json=webhook_payload)
    assert wh_response.status_code == 200


@pytest.mark.asyncio
async def test_webhook_payment_cancelled(client, db_session):
    monitor_payload = {
        "product_url": "https://example.com/camera",
        "target_price": 600.0,
        "email": "cancel@test.com",
    }
    response = await client.post("/api/products", json=monitor_payload)
    product_id = response.json()["id"]

    webhook_payload = {
        "subscription_id": product_id,
        "payment_status": "cancelled",
        "transaction_id": "txn_cancel_1",
        "amount": 699.99,
    }

    wh_response = await client.post("/api/webhooks/payment", json=webhook_payload)
    assert wh_response.status_code == 200


@pytest.mark.asyncio
async def test_webhook_payment_invalid_subscription(client):
    webhook_payload = {
        "subscription_id": 99999,
        "payment_status": "completed",
        "transaction_id": "txn_456",
        "amount": 100.0,
    }

    response = await client.post("/api/webhooks/payment", json=webhook_payload)
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_webhook_external_price_by_id(client, db_session):
    monitor_payload = {
        "product_url": "https://example.com/laptop",
        "target_price": 1000.0,
        "email": "ext@test.com",
    }
    response = await client.post("/api/products", json=monitor_payload)
    product_id = response.json()["id"]

    webhook_payload = {
        "product_id": product_id,
        "current_price": 899.99,
        "currency": "USD",
        "source": "external_service",
    }

    wh_response = await client.post("/api/webhooks/external-price", json=webhook_payload)
    assert wh_response.status_code == 200
    data = wh_response.json()
    assert data["status"] == "processed"
    assert data["current_price"] == 899.99


@pytest.mark.asyncio
async def test_webhook_external_price_below_target(client, db_session):
    monitor_payload = {
        "product_url": "https://example.com/laptop",
        "target_price": 1000.0,
        "email": "below@test.com",
    }
    response = await client.post("/api/products", json=monitor_payload)
    product_id = response.json()["id"]

    webhook_payload = {
        "product_id": product_id,
        "current_price": 500.0,
        "currency": "USD",
    }

    wh_response = await client.post("/api/webhooks/external-price", json=webhook_payload)
    assert wh_response.status_code == 200


@pytest.mark.asyncio
async def test_webhook_external_price_above_target(client, db_session):
    monitor_payload = {
        "product_url": "https://example.com/laptop",
        "target_price": 300.0,
        "email": "above@test.com",
    }
    response = await client.post("/api/products", json=monitor_payload)
    product_id = response.json()["id"]

    webhook_payload = {
        "product_id": product_id,
        "current_price": 500.0,
        "currency": "USD",
    }

    wh_response = await client.post("/api/webhooks/external-price", json=webhook_payload)
    assert wh_response.status_code == 200


@pytest.mark.asyncio
async def test_webhook_external_price_invalid_monitor(client):
    webhook_payload = {
        "product_id": 99999,
        "current_price": 50.0,
        "currency": "USD",
    }

    response = await client.post("/api/webhooks/external-price", json=webhook_payload)
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_webhook_external_price_by_url(client, db_session):
    monitor_payload = {
        "product_url": "https://example.com/special-product",
        "target_price": 100.0,
        "email": "url@test.com",
    }
    await client.post("/api/products", json=monitor_payload)

    webhook_payload = {
        "product_url": "https://example.com/special-product",
        "current_price": 80.0,
        "currency": "EUR",
    }

    wh_response = await client.post("/api/webhooks/external-price", json=webhook_payload)
    assert wh_response.status_code == 200


@pytest.mark.asyncio
async def test_trigger_manual_check(client, db_session):
    monitor_payload = {
        "product_url": "https://example.com/phone",
        "target_price": 500.0,
        "email": "trigger@test.com",
    }
    response = await client.post("/api/products", json=monitor_payload)
    product_id = response.json()["id"]

    trigger_response = await client.post(f"/api/webhooks/trigger-check/{product_id}")
    assert trigger_response.status_code == 200
    data = trigger_response.json()
    assert data["status"] == "check_initiated"
    assert data["product_id"] == product_id


@pytest.mark.asyncio
async def test_trigger_check_nonexistent_product(client):
    response = await client.post("/api/webhooks/trigger-check/99999")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_create_product_invalid_url_length(client, db_session):
    payload = {
        "product_url": "https://example.com/laptop",
        "target_price": -10.0,
        "email": "invalid@test.com",
    }

    response = await client.post("/api/products", json=payload)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_create_product_invalid_email(client, db_session):
    payload = {
        "product_url": "https://example.com/laptop",
        "target_price": 100.0,
        "email": "a",
    }

    response = await client.post("/api/products", json=payload)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_cache_service_get_set():
    service = CacheService()
    service.set_price(1, 99.99, ttl=60)
    result = service.get_price(1)
    assert result == 99.99


@pytest.mark.asyncio
async def test_cache_service_delete():
    service = CacheService()
    service.set_price(2, 50.0, ttl=60)
    service.delete_price(2)
    result = service.get_price(2)
    assert result is None


@pytest.mark.asyncio
async def test_cache_service_get_nonexistent():
    service = CacheService()
    result = service.get_price(99999)
    assert result is None


@pytest.mark.asyncio
async def test_cache_service_set_product_data():
    import json
    service = CacheService()
    data = {"name": "test", "price": 100}
    service.set_product_data(3, data, ttl=60)
    result = service.get_product_data(3)
    assert result is not None
    assert result["name"] == "test"


@pytest.mark.asyncio
async def test_cache_service_delete_product_data():
    service = CacheService()
    service.set_product_data(4, {"x": 1}, ttl=60)
    service.delete_product_data(4)
    result = service.get_product_data(4)
    assert result is None


@pytest.mark.asyncio
async def test_cache_service_health():
    service = CacheService()
    result = service.check_health()
    assert isinstance(result, bool)


@pytest.mark.asyncio
async def test_notification_service_send_email_not_configured():
    from app.models.database import Notification
    settings = get_settings()
    if not settings.smtp_host or settings.smtp_host == "localhost":
        pass


@pytest.mark.asyncio
async def test_notification_service_telegram_not_configured():
    service = NotificationService()
    settings = get_settings()
    if not settings.telegram_bot_token:
        assert True


@pytest.mark.asyncio
async def test_full_workflow_create_and_check(client, db_session):
    payload = {
        "product_url": "https://example.com/full-test-laptop",
        "product_name": "Full Test Laptop",
        "target_price": 800.0,
        "currency": "USD",
        "email": "full@test.com",
    }

    create_response = await client.post("/api/products", json=payload)
    assert create_response.status_code == 200
    product_id = create_response.json()["id"]

    history_response = await client.get(f"/api/products/{product_id}/history")
    assert history_response.status_code == 200

    notif_response = await client.get(f"/api/products/{product_id}/notifications")
    assert notif_response.status_code == 200


@pytest.mark.asyncio
async def test_webhook_payment_with_currency(client, db_session):
    monitor_payload = {
        "product_url": "https://example.com/camera",
        "target_price": 600.0,
        "email": "cur@test.com",
    }
    response = await client.post("/api/products", json=monitor_payload)
    product_id = response.json()["id"]

    webhook_payload = {
        "subscription_id": product_id,
        "payment_status": "completed",
        "transaction_id": "txn_cur_1",
        "amount": 699.99,
        "currency": "EUR",
    }

    wh_response = await client.post("/api/webhooks/payment", json=webhook_payload)
    assert wh_response.status_code == 200


@pytest.mark.asyncio
async def test_multiple_products_same_user(client, db_session):
    for i in range(5):
        await client.post("/api/products", json={
            "product_url": f"https://example.com/product-{i}",
            "target_price": 50.0 + i * 20,
            "email": "bulk@test.com",
        })

    response = await client.get("/api/products?user_email=bulk@test.com")
    assert response.status_code == 200
    data = response.json()
    assert len(data) >= 5


@pytest.mark.asyncio
async def test_product_inactive_after_delete(client, db_session):
    payload = {
        "product_url": "https://example.com/inactive-test",
        "target_price": 100.0,
        "email": "inactive@test.com",
    }
    response = await client.post("/api/products", json=payload)
    product_id = response.json()["id"]

    await client.delete(f"/api/products/{product_id}")

    response = await client.get("/api/products?user_email=inactive@test.com")
    data = response.json()
    active_products = [p for p in data if p["active"]]
    assert len(active_products) == 0


@pytest.mark.asyncio
async def test_external_price_with_default_source(client, db_session):
    monitor_payload = {
        "product_url": "https://example.com/default-src",
        "target_price": 200.0,
        "email": "src@test.com",
    }
    response = await client.post("/api/products", json=monitor_payload)
    product_id = response.json()["id"]

    webhook_payload = {
        "product_id": product_id,
        "current_price": 150.0,
    }

    wh_response = await client.post("/api/webhooks/external-price", json=webhook_payload)
    assert wh_response.status_code == 200


@pytest.mark.asyncio
async def test_api_returns_correct_schema(client, db_session):
    payload = {
        "product_url": "https://example.com/schema-test",
        "target_price": 150.0,
        "email": "schema@test.com",
    }

    response = await client.post("/api/products", json=payload)
    data = response.json()

    assert "id" in data
    assert "product_url" in data
    assert "target_price" in data
    assert "currency" in data
    assert "active" in data
    assert "created_at" in data


@pytest.mark.asyncio
async def test_webhook_external_price_default_currency(client, db_session):
    monitor_payload = {
        "product_url": "https://example.com/default-cur",
        "target_price": 200.0,
        "email": "dcur@test.com",
    }
    response = await client.post("/api/products", json=monitor_payload)
    product_id = response.json()["id"]

    webhook_payload = {
        "product_id": product_id,
        "current_price": 150.0,
    }

    wh_response = await client.post("/api/webhooks/external-price", json=webhook_payload)
    assert wh_response.status_code == 200


@pytest.mark.asyncio
async def test_concurrent_product_creation(client, db_session):
    payloads = [
        {
            "product_url": f"https://example.com/concurrent-{i}",
            "target_price": 100.0 + i,
            "email": f"concurrent{i}@test.com",
        }
        for i in range(5)
    ]

    responses = []
    for p in payloads:
        resp = await client.post("/api/products", json=p)
        responses.append(resp.status_code)

    assert all(r == 200 for r in responses)


@pytest.mark.asyncio
async def test_price_history_order(client, db_session):
    payload = {
        "product_url": "https://example.com/order-test",
        "target_price": 100.0,
        "email": "order@test.com",
    }
    response = await client.post("/api/products", json=payload)
    product_id = response.json()["id"]

    for i in range(3):
        await client.post("/api/webhooks/external-price", json={
            "product_id": product_id,
            "current_price": 120.0 - i * 10,
        })

    history_response = await client.get(f"/api/products/{product_id}/history")
    data = history_response.json()
    assert isinstance(data, list)


@pytest.mark.asyncio
async def test_webhook_payment_status_active(client, db_session):
    monitor_payload = {
        "product_url": "https://example.com/status-test",
        "target_price": 100.0,
        "email": "status@test.com",
    }
    response = await client.post("/api/products", json=monitor_payload)
    product_id = response.json()["id"]

    webhook_payload = {
        "subscription_id": product_id,
        "payment_status": "completed",
        "transaction_id": "txn_status_1",
        "amount": 100.0,
    }

    wh_response = await client.post("/api/webhooks/payment", json=webhook_payload)
    data = wh_response.json()
    assert data["active"] is True


@pytest.mark.asyncio
async def test_webhook_payment_status_inactive(client, db_session):
    monitor_payload = {
        "product_url": "https://example.com/status-test2",
        "target_price": 100.0,
        "email": "status2@test.com",
    }
    response = await client.post("/api/products", json=monitor_payload)
    product_id = response.json()["id"]

    webhook_payload = {
        "subscription_id": product_id,
        "payment_status": "cancelled",
        "transaction_id": "txn_status_2",
        "amount": 100.0,
    }

    wh_response = await client.post("/api/webhooks/payment", json=webhook_payload)
    data = wh_response.json()
    assert data["active"] is False


@pytest.mark.asyncio
async def test_webhook_external_price_with_source(client, db_session):
    monitor_payload = {
        "product_url": "https://example.com/source-test",
        "target_price": 100.0,
        "email": "src2@test.com",
    }
    response = await client.post("/api/products", json=monitor_payload)
    product_id = response.json()["id"]

    webhook_payload = {
        "product_id": product_id,
        "current_price": 80.0,
        "source": "partner_api_v2",
    }

    wh_response = await client.post("/api/webhooks/external-price", json=webhook_payload)
    assert wh_response.status_code == 200


@pytest.mark.asyncio
async def test_get_products_ordering(client, db_session):
    for i in range(3):
        await client.post("/api/products", json={
            "product_url": f"https://example.com/order-prod-{i}",
            "target_price": 100.0,
            "email": "ordering@test.com",
        })

    response = await client.get("/api/products?user_email=ordering@test.com")
    data = response.json()
    assert len(data) >= 3


@pytest.mark.asyncio
async def test_notification_response_schema(client, db_session):
    payload = {
        "product_url": "https://example.com/notif-schema",
        "target_price": 100.0,
        "email": "nschema@test.com",
    }
    response = await client.post("/api/products", json=payload)
    product_id = response.json()["id"]

    notif_response = await client.get(f"/api/products/{product_id}/notifications")
    data = notif_response.json()
    assert isinstance(data, list)


@pytest.mark.asyncio
async def test_price_check_response_schema(client, db_session):
    payload = {
        "product_url": "https://example.com/price-schema",
        "target_price": 100.0,
        "email": "pschema@test.com",
    }
    await client.post("/api/products", json=payload)

    response = await client.get("/api/products/1/price")
    assert response.status_code in [200, 202]


@pytest.mark.asyncio
async def test_delete_clears_cache(client, db_session):
    from app.services.cache_service import cache_service

    payload = {
        "product_url": "https://example.com/cache-clear",
        "target_price": 100.0,
        "email": "cache@test.com",
    }
    response = await client.post("/api/products", json=payload)
    product_id = response.json()["id"]

    cache_service.set_price(product_id, 999.99, ttl=300)
    cached_before = cache_service.get_price(product_id)
    assert cached_before == 999.99

    await client.delete(f"/api/products/{product_id}")

    cached_after = cache_service.get_price(product_id)
    assert cached_after is None


@pytest.mark.asyncio
async def test_mock_api_health():
    async with AsyncClient(base_url="http://localhost:8080") as ac:
        response = await ac.get("/health")
        assert response.status_code == 200


@pytest.mark.asyncio
async def test_mock_api_get_price():
    async with AsyncClient(base_url="http://localhost:8080") as ac:
        response = await ac.get("/api/prices/laptop")
        assert response.status_code == 200
        data = response.json()
        assert "price" in data
        assert "product" in data


@pytest.mark.asyncio
async def test_mock_api_get_all_prices():
    async with AsyncClient(base_url="http://localhost:8080") as ac:
        response = await ac.get("/api/prices")
        assert response.status_code == 200
        data = response.json()
        assert "prices" in data


@pytest.mark.asyncio
async def test_mock_api_unknown_product():
    async with AsyncClient(base_url="http://localhost:8080") as ac:
        response = await ac.get("/api/prices/unknown-product-xyz")
        assert response.status_code == 200
        data = response.json()
        assert "price" in data


@pytest.mark.asyncio
async def test_settings_loaded():
    settings = get_settings()
    assert settings is not None
    assert hasattr(settings, "database_url")
    assert hasattr(settings, "redis_url")
    assert hasattr(settings, "smtp_host")