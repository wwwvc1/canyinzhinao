from datetime import date, datetime
from sqlalchemy import Boolean, Date, DateTime, Float, Integer, String, Text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from mcp_server.config import get_mcp_settings


class ROBase(DeclarativeBase):
    pass


class StoreRO(ROBase):
    __tablename__ = "stores"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_code: Mapped[str] = mapped_column(String(32))
    store_name: Mapped[str] = mapped_column(String(128))
    region_code: Mapped[str] = mapped_column(String(32))
    region_name: Mapped[str] = mapped_column(String(64))
    city: Mapped[str] = mapped_column(String(64))
    address: Mapped[str] = mapped_column(String(255))
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(32))


class DishRO(ROBase):
    __tablename__ = "dishes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dish_code: Mapped[str] = mapped_column(String(32))
    dish_name: Mapped[str] = mapped_column(String(128))
    category: Mapped[str] = mapped_column(String(64))
    price: Mapped[float] = mapped_column(Float)
    is_active: Mapped[bool] = mapped_column(Boolean)


class IngredientRO(ROBase):
    __tablename__ = "ingredients"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ingredient_code: Mapped[str] = mapped_column(String(32))
    ingredient_name: Mapped[str] = mapped_column(String(128))
    unit: Mapped[str] = mapped_column(String(16))
    category: Mapped[str] = mapped_column(String(64))
    baseline_loss_rate_pct: Mapped[float] = mapped_column(Float)
    unit_cost: Mapped[float] = mapped_column(Float)


class StoreInventoryRO(ROBase):
    __tablename__ = "store_inventory"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_code: Mapped[str] = mapped_column(String(32))
    ingredient_code: Mapped[str] = mapped_column(String(32))
    current_stock_qty: Mapped[float] = mapped_column(Float)
    safety_stock_qty: Mapped[float] = mapped_column(Float)
    surplus_threshold_qty: Mapped[float] = mapped_column(Float)
    nearest_expiry_date: Mapped[date] = mapped_column(Date)
    updated_at: Mapped[datetime] = mapped_column(DateTime)


class MemberRO(ROBase):
    __tablename__ = "members"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    member_code: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(64))
    tier: Mapped[str] = mapped_column(String(32))
    points: Mapped[int] = mapped_column(Integer)
    balance: Mapped[float] = mapped_column(Float)
    coupons_count: Mapped[int] = mapped_column(Integer)
    home_store_code: Mapped[str] = mapped_column(String(32))
    total_spend: Mapped[float] = mapped_column(Float)
    visit_count: Mapped[int] = mapped_column(Integer)


class OrderRO(ROBase):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_no: Mapped[str] = mapped_column(String(64))
    store_code: Mapped[str] = mapped_column(String(32))
    table_no: Mapped[str] = mapped_column(String(32))
    member_code: Mapped[str | None] = mapped_column(String(32))
    gross_amount: Mapped[float] = mapped_column(Float)
    discount_amount: Mapped[float] = mapped_column(Float)
    paid_amount: Mapped[float] = mapped_column(Float)
    points_earned: Mapped[int] = mapped_column(Integer)
    channel: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime)


class OrderItemRO(ROBase):
    __tablename__ = "order_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_no: Mapped[str] = mapped_column(String(64))
    dish_code: Mapped[str] = mapped_column(String(32))
    dish_name: Mapped[str] = mapped_column(String(128))
    category: Mapped[str] = mapped_column(String(64))
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[float] = mapped_column(Float)
    subtotal: Mapped[float] = mapped_column(Float)


class LossRecordRO(ROBase):
    __tablename__ = "loss_records"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    store_code: Mapped[str] = mapped_column(String(32))
    ingredient_code: Mapped[str] = mapped_column(String(32))
    record_date: Mapped[date] = mapped_column(Date)
    theoretical_usage_qty: Mapped[float] = mapped_column(Float)
    actual_usage_qty: Mapped[float] = mapped_column(Float)
    loss_qty: Mapped[float] = mapped_column(Float)
    loss_rate_pct: Mapped[float] = mapped_column(Float)
    cause_category: Mapped[str] = mapped_column(String(64))
    cause_detail: Mapped[str] = mapped_column(String(255))
    severity: Mapped[str] = mapped_column(String(16))


class ReplenishmentRequestRO(ROBase):
    __tablename__ = "replenishment_requests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    request_no: Mapped[str] = mapped_column(String(64))
    source_store_code: Mapped[str] = mapped_column(String(32))
    source_store_name: Mapped[str] = mapped_column(String(128))
    target_store_code: Mapped[str] = mapped_column(String(32))
    target_store_name: Mapped[str] = mapped_column(String(128))
    ingredient_code: Mapped[str] = mapped_column(String(32))
    ingredient_name: Mapped[str] = mapped_column(String(128))
    quantity: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32))
    created_by: Mapped[str] = mapped_column(String(64))
    approved_by: Mapped[str | None] = mapped_column(String(64))
    approval_comment: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)


_ro_engine: AsyncEngine | None = None
_ro_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_ro_engine() -> AsyncEngine:
    global _ro_engine
    if _ro_engine is None:
        settings = get_mcp_settings()
        _ro_engine = create_async_engine(
            settings.mysql_ro_dsn,
            pool_pre_ping=True,
            pool_recycle=1800,
            pool_size=8,
            max_overflow=8,
        )
    return _ro_engine


def get_ro_session_factory() -> async_sessionmaker[AsyncSession]:
    global _ro_session_factory
    if _ro_session_factory is None:
        _ro_session_factory = async_sessionmaker(
            bind=get_ro_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
        )
    return _ro_session_factory
