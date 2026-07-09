from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime
from enum import Enum


class NotificationType(str, Enum):
    PRICE_DROP = "price_drop"
    PRICE_ALERT = "price_alert"
    WEBHOOK_UPDATE = "webhook_update"


class ProductCreate(BaseModel):
    product_url: str = Field(..., min_length=10, max_length=2048)
    product_name: Optional[str] = None
    target_price: float = Field(..., gt=0)
    currency: Optional[str] = "USD"
    email: str = Field(..., min_length=5)
    telegram_id: Optional[str] = None


class ProductResponse(BaseModel):
    id: int
    product_url: str
    product_name: Optional[str]
    target_price: float
    currency: str
    active: bool
    created_at: datetime

    class Config:
        from_attributes = True


class PriceCheckResponse(BaseModel):
    product_id: int
    current_price: Optional[float]
    currency: str
    is_below_target: bool
    cached: bool
    checked_at: datetime


class WebhookPaymentPayload(BaseModel):
    subscription_id: int
    payment_status: str
    transaction_id: str
    amount: float
    currency: Optional[str] = "USD"


class WebhookExternalPricePayload(BaseModel):
    product_url: Optional[str] = None
    product_id: Optional[int] = None
    current_price: float
    currency: Optional[str] = "USD"
    source: str = "external_service"


class NotificationResponse(BaseModel):
    id: int
    notification_type: str
    status: str
    channel: str
    created_at: datetime

    class Config:
        from_attributes = True


class HealthResponse(BaseModel):
    status: str
    database: str
    redis: str