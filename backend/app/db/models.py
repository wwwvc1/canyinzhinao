from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Region(Base):
    __tablename__ = "regions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    region_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    region_name: Mapped[str] = mapped_column(String(64), nullable=False)


class Store(Base):
    __tablename__ = "stores"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    store_name: Mapped[str] = mapped_column(String(128), nullable=False)
    region_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    region_name: Mapped[str] = mapped_column(String(64), nullable=False)
    city: Mapped[str] = mapped_column(String(64), nullable=False)
    address: Mapped[str] = mapped_column(String(255), nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="open", nullable=False)
    manager_user_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    region_manager_user_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)


class UserAccount(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    phone: Mapped[str | None] = mapped_column(String(20), unique=True, nullable=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    store_code: Mapped[str] = mapped_column(String(32), nullable=False)
    region_code: Mapped[str] = mapped_column(String(32), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_created", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor_user_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    actor_name: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[str] = mapped_column(String(64), nullable=False)
    summary: Mapped[str] = mapped_column(String(255), nullable=False)
    detail_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)


class Dish(Base):
    __tablename__ = "dishes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dish_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    dish_name: Mapped[str] = mapped_column(String(128), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    price: Mapped[float] = mapped_column(Float, nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    badge: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Ingredient(Base):
    __tablename__ = "ingredients"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ingredient_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    ingredient_name: Mapped[str] = mapped_column(String(128), nullable=False)
    unit: Mapped[str] = mapped_column(String(16), default="kg", nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    baseline_loss_rate_pct: Mapped[float] = mapped_column(Float, default=3.0, nullable=False)
    unit_cost: Mapped[float] = mapped_column(Float, default=50.0, nullable=False)


class DishBOM(Base):
    __tablename__ = "dish_bom"
    __table_args__ = (UniqueConstraint("dish_code", "ingredient_code", name="uq_dish_ing"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dish_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("dishes.dish_code"), nullable=False, index=True
    )
    ingredient_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("ingredients.ingredient_code"), nullable=False, index=True
    )
    qty_per_serving: Mapped[float] = mapped_column(Float, nullable=False)


class StoreInventory(Base):
    __tablename__ = "store_inventory"
    __table_args__ = (UniqueConstraint("store_code", "ingredient_code", name="uq_store_ing"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("stores.store_code"), nullable=False, index=True
    )
    ingredient_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("ingredients.ingredient_code"), nullable=False, index=True
    )
    current_stock_qty: Mapped[float] = mapped_column(Float, nullable=False)
    safety_stock_qty: Mapped[float] = mapped_column(Float, nullable=False)
    surplus_threshold_qty: Mapped[float] = mapped_column(Float, nullable=False)
    nearest_expiry_date: Mapped[date] = mapped_column(Date, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )


class Member(Base):
    __tablename__ = "members"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    member_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    tier: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    points: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    balance: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    coupons_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    home_store_code: Mapped[str] = mapped_column(String(32), nullable=False)
    total_spend: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    visit_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (Index("ix_orders_store_created", "store_code", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_no: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    store_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("stores.store_code"), nullable=False, index=True
    )
    table_no: Mapped[str] = mapped_column(String(32), nullable=False)
    member_code: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    gross_amount: Mapped[float] = mapped_column(Float, nullable=False)
    discount_amount: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    paid_amount: Mapped[float] = mapped_column(Float, nullable=False)
    points_earned: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    channel: Mapped[str] = mapped_column(String(32), default="dine_in", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_no: Mapped[str] = mapped_column(
        String(64), ForeignKey("orders.order_no"), nullable=False, index=True
    )
    dish_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("dishes.dish_code"), nullable=False, index=True
    )
    dish_name: Mapped[str] = mapped_column(String(128), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[float] = mapped_column(Float, nullable=False)
    subtotal: Mapped[float] = mapped_column(Float, nullable=False)


class LossRecord(Base):
    __tablename__ = "loss_records"
    __table_args__ = (
        UniqueConstraint("store_code", "ingredient_code", "record_date", name="uq_loss_daily"),
        Index("ix_loss_store_date", "store_code", "record_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("stores.store_code"), nullable=False, index=True
    )
    ingredient_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("ingredients.ingredient_code"), nullable=False, index=True
    )
    record_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    theoretical_usage_qty: Mapped[float] = mapped_column(Float, nullable=False)
    actual_usage_qty: Mapped[float] = mapped_column(Float, nullable=False)
    loss_qty: Mapped[float] = mapped_column(Float, nullable=False)
    loss_rate_pct: Mapped[float] = mapped_column(Float, nullable=False)
    cause_category: Mapped[str] = mapped_column(String(64), nullable=False)
    cause_detail: Mapped[str] = mapped_column(String(255), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), default="normal", nullable=False)


class ReplenishmentRequest(Base):
    __tablename__ = "replenishment_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_no: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    source_store_code: Mapped[str] = mapped_column(String(32), nullable=False)
    source_store_name: Mapped[str] = mapped_column(String(128), nullable=False)
    target_store_code: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    target_store_name: Mapped[str] = mapped_column(String(128), nullable=False)
    ingredient_code: Mapped[str] = mapped_column(String(32), nullable=False)
    ingredient_name: Mapped[str] = mapped_column(String(128), nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), default="kg", nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False, index=True)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    approved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approval_comment: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    thread_id: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    user_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    store_code: Mapped[str] = mapped_column(String(32), nullable=False)
    region_code: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    has_pending_interrupt: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    interrupt_payload: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (Index("ix_chat_msg_thread_created", "thread_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    message_uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    thread_id: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    tool_traces: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    charts: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    interrupt: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
