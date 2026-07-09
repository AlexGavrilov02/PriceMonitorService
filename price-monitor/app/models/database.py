from sqlalchemy import Column, Integer, String, Float, Boolean, DateTime, ForeignKey, Text, create_engine
from sqlalchemy.orm import declarative_base, relationship, Session
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from datetime import datetime

from app.config import get_settings

settings = get_settings()

engine = create_async_engine(settings.database_url, echo=False)
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

Base = declarative_base()


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    telegram_id = Column(String(100), nullable=True)

    monitors = relationship("ProductMonitor", back_populates="user", cascade="all, delete-orphan")
    notifications = relationship("Notification", back_populates="user", cascade="all, delete-orphan")


class ProductMonitor(Base):
    __tablename__ = "product_monitors"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    product_url = Column(String(2048), nullable=False)
    product_name = Column(String(500), nullable=True)
    target_price = Column(Float, nullable=False)
    currency = Column(String(10), default="USD")
    active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user = relationship("User", back_populates="monitors")
    price_history = relationship("PriceHistory", back_populates="product_monitor", cascade="all, delete-orphan")
    notifications = relationship("Notification", back_populates="product_monitor", cascade="all, delete-orphan")


class PriceHistory(Base):
    __tablename__ = "price_history"

    id = Column(Integer, primary_key=True, index=True)
    product_monitor_id = Column(Integer, ForeignKey("product_monitors.id"), nullable=False)
    price = Column(Float, nullable=False)
    currency = Column(String(10), default="USD")
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)
    source = Column(String(50), default="external_api")

    product_monitor = relationship("ProductMonitor", back_populates="price_history")


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    product_monitor_id = Column(Integer, ForeignKey("product_monitors.id"), nullable=True)
    notification_type = Column(String(50), nullable=False)
    status = Column(String(20), default="pending")
    channel = Column(String(20), default="email")
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="notifications")
    product_monitor = relationship("ProductMonitor", back_populates="notifications")


async def get_async_session():
    async with async_session() as session:
        yield session


async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)