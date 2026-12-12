from datetime import date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import func, select

from backend.app.api.deps import get_current_user
from backend.app.core.security import UserContext
from backend.app.db.models import LossRecord, Order, OrderItem, Store, UserAccount
from backend.app.db.session import get_rw_session_factory

router = APIRouter(prefix="/api/v1/map", tags=["map"])

HealthLevel = Literal["healthy", "warning", "critical"]


class StoreMapPeriodOut(BaseModel):
    days: int
    date_from: str
    date_to: str


class StoreMapSummaryOut(BaseModel):
    total_stores: int
    healthy_count: int
    warning_count: int
    critical_count: int
    total_revenue: float
    avg_loss_rate_pct: float


class StoreMapPointOut(BaseModel):
    store_code: str
    store_name: str
    region_code: str
    region_name: str
    city: str
    address: str
    latitude: float
    longitude: float
    status: str
    manager_name: str | None
    region_manager_name: str | None
    health_level: HealthLevel
    health_label: str
    health_color: str
    period_revenue: float
    today_revenue: float
    period_orders: int
    avg_ticket: float
    loss_rate_pct: float
    alert_count: int
    top_dish_name: str


class StoreMapResponseOut(BaseModel):
    period: StoreMapPeriodOut
    summary: StoreMapSummaryOut
    points: list[StoreMapPointOut]


def _classify_store_health(loss_rate_pct: float, alert_count: int) -> tuple[HealthLevel, str, str]:
    """Classify store health into critical (#BA1A1A), warning (#D97706), or healthy (#15803D)."""
    if loss_rate_pct >= 6.0 or alert_count >= 2:
        return "critical", "高损耗风险", "#BA1A1A"
    if loss_rate_pct >= 4.0 or alert_count == 1:
        return "warning", "需关注预警", "#D97706"
    return "healthy", "健康经营", "#15803D"


@router.get("/stores", response_model=StoreMapResponseOut)
async def get_national_store_map(
    days: int = Query(default=7, ge=1, le=30),
    user_ctx: UserContext = Depends(get_current_user),
):
    """Return national store coordinates, personnel, operational KPIs, and health levels (hq_director only)."""
    if user_ctx.role != "hq_director":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "FORBIDDEN_ROLE",
                "message": "零信任权限限制：仅全国总部经营分析总监可查看全国店铺经营地图。",
            },
        )

    today = date.today()
    date_from = today - timedelta(days=days - 1)
    date_to = today
    period_start = datetime(date_from.year, date_from.month, date_from.day, 0, 0, 0)
    today_start = datetime(today.year, today.month, today.day, 0, 0, 0)
    period_end_excl = today_start + timedelta(days=1)
    three_days_ago = today - timedelta(days=2)

    factory = get_rw_session_factory()
    async with factory() as session:
        stores = list((await session.scalars(select(Store).order_by(Store.store_code))).all())
        if not stores:
            return StoreMapResponseOut(
                period=StoreMapPeriodOut(
                    days=days,
                    date_from=date_from.isoformat(),
                    date_to=date_to.isoformat(),
                ),
                summary=StoreMapSummaryOut(
                    total_stores=0,
                    healthy_count=0,
                    warning_count=0,
                    critical_count=0,
                    total_revenue=0.0,
                    avg_loss_rate_pct=0.0,
                ),
                points=[],
            )

        user_ids = {
            uid
            for s in stores
            for uid in (s.manager_user_id, s.region_manager_user_id)
            if uid
        }
        user_name_map: dict[str, str] = {}
        if user_ids:
            user_rows = (
                await session.execute(
                    select(UserAccount.user_id, UserAccount.display_name).where(
                        UserAccount.user_id.in_(user_ids)
                    )
                )
            ).all()
            user_name_map = {r.user_id: r.display_name for r in user_rows}

        period_order_rows = (
            await session.execute(
                select(
                    Order.store_code,
                    func.coalesce(func.sum(Order.paid_amount), 0.0).label("rev"),
                    func.count(Order.id).label("cnt"),
                )
                .where(Order.created_at >= period_start, Order.created_at < period_end_excl)
                .group_by(Order.store_code)
            )
        ).all()
        period_order_map = {
            r.store_code: (round(float(r.rev), 2), int(r.cnt)) for r in period_order_rows
        }

        today_order_rows = (
            await session.execute(
                select(
                    Order.store_code,
                    func.coalesce(func.sum(Order.paid_amount), 0.0).label("rev"),
                )
                .where(Order.created_at >= today_start, Order.created_at < period_end_excl)
                .group_by(Order.store_code)
            )
        ).all()
        today_rev_map = {r.store_code: round(float(r.rev), 2) for r in today_order_rows}

        dish_rows = (
            await session.execute(
                select(
                    Order.store_code,
                    OrderItem.dish_name,
                    func.coalesce(func.sum(OrderItem.quantity), 0).label("qty"),
                )
                .join(Order, OrderItem.order_no == Order.order_no)
                .where(Order.created_at >= period_start, Order.created_at < period_end_excl)
                .group_by(Order.store_code, OrderItem.dish_name)
                .order_by(Order.store_code, func.sum(OrderItem.quantity).desc(), OrderItem.dish_name.asc())
            )
        ).all()
        top_dish_map: dict[str, str] = {}
        for r in dish_rows:
            if r.store_code not in top_dish_map:
                top_dish_map[r.store_code] = r.dish_name

        loss_rows = (
            await session.execute(
                select(
                    LossRecord.store_code,
                    func.coalesce(func.avg(LossRecord.loss_rate_pct), 0.0).label("loss"),
                )
                .where(LossRecord.record_date >= date_from, LossRecord.record_date <= date_to)
                .group_by(LossRecord.store_code)
            )
        ).all()
        loss_map = {r.store_code: round(float(r.loss), 2) for r in loss_rows}

        alert_rows = (
            await session.execute(
                select(
                    LossRecord.store_code,
                    func.count(func.distinct(LossRecord.ingredient_code)).label("alerts"),
                )
                .where(
                    LossRecord.record_date >= three_days_ago,
                    LossRecord.record_date <= date_to,
                    LossRecord.severity.in_(["high", "medium"]),
                )
                .group_by(LossRecord.store_code)
            )
        ).all()
        alert_map = {r.store_code: int(r.alerts) for r in alert_rows}

    points: list[StoreMapPointOut] = []
    for s in stores:
        period_rev, period_orders = period_order_map.get(s.store_code, (0.0, 0))
        today_rev = today_rev_map.get(s.store_code, 0.0)
        avg_ticket = round(period_rev / period_orders, 2) if period_orders else 0.0
        loss_rate_pct = loss_map.get(s.store_code, 0.0)
        alert_count = alert_map.get(s.store_code, 0)
        health_level, health_label, health_color = _classify_store_health(loss_rate_pct, alert_count)

        points.append(
            StoreMapPointOut(
                store_code=s.store_code,
                store_name=s.store_name,
                region_code=s.region_code,
                region_name=s.region_name,
                city=s.city,
                address=s.address,
                latitude=s.latitude,
                longitude=s.longitude,
                status=s.status,
                manager_name=user_name_map.get(s.manager_user_id) if s.manager_user_id else None,
                region_manager_name=(
                    user_name_map.get(s.region_manager_user_id) if s.region_manager_user_id else None
                ),
                health_level=health_level,
                health_label=health_label,
                health_color=health_color,
                period_revenue=period_rev,
                today_revenue=today_rev,
                period_orders=period_orders,
                avg_ticket=avg_ticket,
                loss_rate_pct=loss_rate_pct,
                alert_count=alert_count,
                top_dish_name=top_dish_map.get(s.store_code, "暂无热销数据"),
            )
        )

    total_stores = len(points)
    healthy_count = sum(1 for p in points if p.health_level == "healthy")
    warning_count = sum(1 for p in points if p.health_level == "warning")
    critical_count = sum(1 for p in points if p.health_level == "critical")
    total_revenue = round(sum(p.period_revenue for p in points), 2)
    avg_loss_rate_pct = (
        round(sum(p.loss_rate_pct for p in points) / total_stores, 2) if total_stores else 0.0
    )

    return StoreMapResponseOut(
        period=StoreMapPeriodOut(
            days=days,
            date_from=date_from.isoformat(),
            date_to=date_to.isoformat(),
        ),
        summary=StoreMapSummaryOut(
            total_stores=total_stores,
            healthy_count=healthy_count,
            warning_count=warning_count,
            critical_count=critical_count,
            total_revenue=total_revenue,
            avg_loss_rate_pct=avg_loss_rate_pct,
        ),
        points=points,
    )
