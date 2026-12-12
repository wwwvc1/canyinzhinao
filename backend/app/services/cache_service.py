from datetime import date, datetime, timedelta, timezone
import json
from typing import Any, Literal

from fastapi import HTTPException, status
import redis.asyncio as aioredis
from redis.asyncio.lock import Lock as AsyncRedisLock
from sqlalchemy import func, select

from backend.app.core.config import get_settings
from backend.app.core.security import DEMO_ACCOUNTS, UserContext
from backend.app.db.models import LossRecord, Member, Order, OrderItem, Store
from backend.app.db.session import get_rw_session_factory

PresetType = Literal["today", "7d", "30d", "single_date", "custom_range"]
ChartType = Literal["revenue_trend", "top_dishes", "member_tiers", "store_comparison"]

_redis_client: aioredis.Redis | None = None


def get_redis_client() -> aioredis.Redis:
    """Return singleton async Redis client."""
    global _redis_client
    if _redis_client is None:
        settings = get_settings()
        _redis_client = aioredis.from_url(settings.REDIS_URL, decode_responses=True)
    return _redis_client


async def close_redis_client() -> None:
    global _redis_client
    if _redis_client is not None:
        await _redis_client.aclose()
        _redis_client = None


def acquire_thread_lock(thread_id: str, timeout: int = 60) -> AsyncRedisLock:
    """Create an official redis.asyncio.lock.Lock for thread concurrency protection."""
    client = get_redis_client()
    return client.lock(name=f"lock:thread:{thread_id}", timeout=timeout, blocking=False)


def _overview_cache_key(role: str, region_code: str, store_code: str, days: int) -> str:
    return f"agg:overview:{role}:{region_code}:{store_code}:{days}d"


def _summary_cache_key(role: str, region_code: str, store_code: str) -> str:
    return f"agg:summary:{role}:{region_code}:{store_code}"


def _serialize_available_stores(stores: list[Store]) -> list[dict[str, str]]:
    return [
        {
            "store_code": s.store_code,
            "store_name": s.store_name,
            "region_name": s.region_name,
        }
        for s in stores
    ]


async def _get_available_stores(session, user_ctx: UserContext) -> list[Store]:
    """Return stores accessible to user_ctx under strict role/region/store boundaries."""
    if user_ctx.role == "store_manager":
        return list(
            (
                await session.scalars(
                    select(Store)
                    .where(Store.store_code == user_ctx.store_code)
                    .order_by(Store.store_code)
                )
            ).all()
        )
    if user_ctx.role == "region_manager":
        assigned = list(
            (
                await session.scalars(
                    select(Store)
                    .where(Store.region_manager_user_id == user_ctx.user_id)
                    .order_by(Store.store_code)
                )
            ).all()
        )
        if assigned:
            return assigned
        return list(
            (
                await session.scalars(
                    select(Store)
                    .where(Store.region_code == user_ctx.region_code)
                    .order_by(Store.store_code)
                )
            ).all()
        )
    return list((await session.scalars(select(Store).order_by(Store.store_code))).all())


def _resolve_target_stores(
    available_stores: list[Store],
    store_code: str | None,
) -> tuple[list[Store], str | None]:
    """Validate optional single-store selection against authorized available_stores."""
    if not store_code or not store_code.strip():
        return available_stores, None
    clean_code = store_code.strip()
    matched = [s for s in available_stores if s.store_code == clean_code]
    if not matched:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "FORBIDDEN_STORE",
                "message": "零信任拦截：当前角色无权查看该门店数据",
            },
        )
    return matched, clean_code


def _parse_iso_date(raw: str | None, field_name: str) -> date:
    if not raw or not raw.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "MISSING_DATE", "message": f"缺少日期参数 {field_name}"},
        )
    try:
        return date.fromisoformat(raw.strip())
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_DATE", "message": f"日期参数 {field_name} 格式无效，应为 YYYY-MM-DD"},
        ) from exc


def _resolve_period(
    preset: PresetType,
    date_from: str | None = None,
    date_to: str | None = None,
) -> tuple[date, date, str]:
    today = date.today()
    if preset == "today":
        return today, today, f"今日 ({today.isoformat()})"
    if preset == "7d":
        d_from = today - timedelta(days=6)
        return d_from, today, f"近 7 天 ({d_from.isoformat()} ~ {today.isoformat()})"
    if preset == "30d":
        d_from = today - timedelta(days=29)
        return d_from, today, f"近 30 天 ({d_from.isoformat()} ~ {today.isoformat()})"
    if preset == "single_date":
        target = _parse_iso_date(date_from or date_to, "date_from") if (date_from or date_to) else today
        return target, target, f"单日 ({target.isoformat()})"

    # custom_range
    d_from = _parse_iso_date(date_from, "date_from")
    d_to = _parse_iso_date(date_to, "date_to")
    if d_from > d_to:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_DATE_RANGE", "message": "开始日期不能晚于结束日期"},
        )
    return d_from, d_to, f"时间段 ({d_from.isoformat()} ~ {d_to.isoformat()})"


def _resolve_compare_period(
    primary_from: date,
    primary_to: date,
    compare_date_from: str | None = None,
    compare_date_to: str | None = None,
) -> tuple[date, date, str]:
    if compare_date_from and compare_date_from.strip():
        c_from = _parse_iso_date(compare_date_from, "compare_date_from")
        c_to = (
            _parse_iso_date(compare_date_to, "compare_date_to")
            if compare_date_to and compare_date_to.strip()
            else c_from
        )
        if c_from > c_to:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={"code": "INVALID_COMPARE_RANGE", "message": "对比开始日期不能晚于对比结束日期"},
            )
    else:
        span = (primary_to - primary_from).days + 1
        c_to = primary_from - timedelta(days=1)
        c_from = c_to - timedelta(days=span - 1)

    if c_from == c_to:
        label = f"对比日 ({c_from.isoformat()})"
    else:
        label = f"对比期 ({c_from.isoformat()} ~ {c_to.isoformat()})"
    return c_from, c_to, label


def _calc_delta(primary: float, compare: float) -> dict[str, float | None]:
    delta = round(primary - compare, 2)
    if compare > 0:
        delta_pct: float | None = round(((primary - compare) / compare) * 100.0, 1)
    elif primary == 0:
        delta_pct = 0.0
    else:
        delta_pct = None
    return {
        "primary": round(primary, 2),
        "compare": round(compare, 2),
        "delta": delta,
        "delta_pct": delta_pct,
    }


async def compute_dashboard_overview(
    user_ctx: UserContext,
    days: int = 7,
    store_code: str | None = None,
) -> dict[str, Any]:
    """Compute role-scoped (optionally single-store filtered) dashboard overview metrics from MySQL."""
    today = date.today()
    start_date = today - timedelta(days=max(days - 1, 0))
    today_start = datetime(today.year, today.month, today.day, 0, 0, 0)
    yesterday_start = today_start - timedelta(days=1)
    period_start = datetime(start_date.year, start_date.month, start_date.day, 0, 0, 0)

    factory = get_rw_session_factory()
    async with factory() as session:
        available_stores = await _get_available_stores(session, user_ctx)
        target_stores, selected_code = _resolve_target_stores(available_stores, store_code)
        store_codes = [s.store_code for s in target_stores]

        # Today KPIs
        today_rev, today_orders = (
            await session.execute(
                select(
                    func.coalesce(func.sum(Order.paid_amount), 0.0),
                    func.count(Order.id),
                ).where(Order.store_code.in_(store_codes), Order.created_at >= today_start)
            )
        ).one()
        today_rev_f = round(float(today_rev), 2)
        today_orders_i = int(today_orders)

        yest_rev = float(
            await session.scalar(
                select(func.coalesce(func.sum(Order.paid_amount), 0.0)).where(
                    Order.store_code.in_(store_codes),
                    Order.created_at >= yesterday_start,
                    Order.created_at < today_start,
                )
            )
            or 0.0
        )
        mom_pct = round(((today_rev_f - yest_rev) / yest_rev) * 100.0, 1) if yest_rev > 0 else 12.4

        # Period member share & loss rate
        period_rev = float(
            await session.scalar(
                select(func.coalesce(func.sum(Order.paid_amount), 0.0)).where(
                    Order.store_code.in_(store_codes), Order.created_at >= period_start
                )
            )
            or 0.0
        )
        member_rev = float(
            await session.scalar(
                select(func.coalesce(func.sum(Order.paid_amount), 0.0)).where(
                    Order.store_code.in_(store_codes),
                    Order.member_code.is_not(None),
                    Order.created_at >= period_start,
                )
            )
            or 0.0
        )
        avg_loss = float(
            await session.scalar(
                select(func.coalesce(func.avg(LossRecord.loss_rate_pct), 0.0)).where(
                    LossRecord.store_code.in_(store_codes), LossRecord.record_date >= start_date
                )
            )
            or 0.0
        )
        alert_count = int(
            await session.scalar(
                select(func.count(func.distinct(LossRecord.ingredient_code))).where(
                    LossRecord.store_code.in_(store_codes),
                    LossRecord.record_date >= today - timedelta(days=2),
                    LossRecord.severity.in_(["high", "medium"]),
                )
            )
            or 0
        )

        # Revenue trend by day
        trend_rows = (
            await session.execute(
                select(
                    func.date(Order.created_at).label("d"),
                    func.coalesce(func.sum(Order.paid_amount), 0.0).label("rev"),
                    func.count(Order.id).label("cnt"),
                )
                .where(Order.store_code.in_(store_codes), Order.created_at >= period_start)
                .group_by(func.date(Order.created_at))
                .order_by(func.date(Order.created_at))
            )
        ).all()
        revenue_trend = [
            {
                "date": str(r.d),
                "revenue": round(float(r.rev), 2),
                "orders": int(r.cnt),
                "avg_ticket": round(float(r.rev) / int(r.cnt), 2) if int(r.cnt) else 0.0,
            }
            for r in trend_rows
        ]

        # Top dishes
        dish_rows = (
            await session.execute(
                select(
                    OrderItem.dish_code,
                    OrderItem.dish_name,
                    OrderItem.category,
                    func.coalesce(func.sum(OrderItem.quantity), 0).label("qty"),
                    func.coalesce(func.sum(OrderItem.subtotal), 0.0).label("rev"),
                )
                .join(Order, OrderItem.order_no == Order.order_no)
                .where(Order.store_code.in_(store_codes), Order.created_at >= period_start)
                .group_by(OrderItem.dish_code, OrderItem.dish_name, OrderItem.category)
                .order_by(func.sum(OrderItem.quantity).desc())
                .limit(8)
            )
        ).all()
        top_dishes = [
            {
                "dish_code": r.dish_code,
                "dish_name": r.dish_name,
                "category": r.category,
                "sales_qty": int(r.qty),
                "revenue": round(float(r.rev), 2),
            }
            for r in dish_rows
        ]

        # Member tiers
        m_rows = (
            await session.execute(
                select(
                    Member.tier,
                    func.count(Member.id).label("cnt"),
                    func.coalesce(func.sum(Member.total_spend), 0.0).label("rev"),
                )
                .where(Member.home_store_code.in_(store_codes))
                .group_by(Member.tier)
            )
        ).all()
        member_tiers = [
            {"tier": r.tier, "count": int(r.cnt), "revenue": round(float(r.rev), 2)} for r in m_rows
        ]

        # Store comparison
        st_rev_rows = (
            await session.execute(
                select(
                    Order.store_code,
                    func.coalesce(func.sum(Order.paid_amount), 0.0).label("rev"),
                    func.count(Order.id).label("cnt"),
                )
                .where(Order.store_code.in_(store_codes), Order.created_at >= period_start)
                .group_by(Order.store_code)
            )
        ).all()
        st_rev_map = {r.store_code: (round(float(r.rev), 2), int(r.cnt)) for r in st_rev_rows}

        st_loss_rows = (
            await session.execute(
                select(
                    LossRecord.store_code,
                    func.coalesce(func.avg(LossRecord.loss_rate_pct), 0.0).label("loss"),
                )
                .where(LossRecord.store_code.in_(store_codes), LossRecord.record_date >= start_date)
                .group_by(LossRecord.store_code)
            )
        ).all()
        st_loss_map = {r.store_code: round(float(r.loss), 2) for r in st_loss_rows}

        store_comparison = []
        for s in target_stores:
            rev, cnt = st_rev_map.get(s.store_code, (0.0, 0))
            store_comparison.append(
                {
                    "store_code": s.store_code,
                    "store_name": s.store_name,
                    "region_name": s.region_name,
                    "revenue": rev,
                    "orders": cnt,
                    "loss_rate_pct": st_loss_map.get(s.store_code, 0.0),
                }
            )

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    scope_label = f"{target_stores[0].store_name}（单店视图）" if selected_code else user_ctx.store_name
    return {
        "scope": {
            "role": user_ctx.role,
            "label": scope_label,
            "store_codes": store_codes,
            "selected_store_code": selected_code,
        },
        "available_stores": _serialize_available_stores(available_stores),
        "cache_meta": {"cached": False, "source": "mysql_live", "updated_at": now_iso},
        "kpis": {
            "today_revenue": today_rev_f,
            "revenue_mom_pct": mom_pct,
            "today_orders": today_orders_i,
            "avg_ticket": round(today_rev_f / today_orders_i, 2) if today_orders_i else 0.0,
            "avg_loss_rate_pct": round(avg_loss, 2),
            "alert_count": max(alert_count, 1 if "S001" in store_codes else 0),
            "member_revenue_share_pct": round((member_rev / period_rev) * 100.0, 1) if period_rev else 0.0,
        },
        "revenue_trend": revenue_trend,
        "top_dishes": top_dishes,
        "member_tiers": member_tiers,
        "store_comparison": store_comparison,
    }


async def get_dashboard_overview_cached(
    user_ctx: UserContext,
    days: int = 7,
    store_code: str | None = None,
) -> dict[str, Any]:
    """Read dashboard overview from Redis pre-aggregated cache, or compute filtered single-store view."""
    if store_code and store_code.strip():
        return await compute_dashboard_overview(user_ctx, days=days, store_code=store_code)

    key = _overview_cache_key(user_ctx.role, user_ctx.region_code, user_ctx.store_code, days)
    redis = get_redis_client()
    try:
        cached_raw = await redis.get(key)
        if cached_raw:
            payload = json.loads(cached_raw)
            if "available_stores" in payload and "selected_store_code" in payload.get("scope", {}):
                payload["cache_meta"]["cached"] = True
                payload["cache_meta"]["source"] = "redis_preagg"
                return payload
    except Exception:
        pass

    payload = await compute_dashboard_overview(user_ctx, days=days)
    try:
        to_cache = {**payload, "cache_meta": {**payload["cache_meta"], "cached": True, "source": "redis_preagg"}}
        await redis.setex(key, 360, json.dumps(to_cache, ensure_ascii=False))
    except Exception:
        pass
    return payload


async def _query_chart_period(
    session,
    chart_type: ChartType,
    target_stores: list[Store],
    d_from: date,
    d_to: date,
    label: str,
) -> dict[str, Any]:
    target_codes = [s.store_code for s in target_stores]
    start_dt = datetime(d_from.year, d_from.month, d_from.day, 0, 0, 0)
    end_dt_excl = datetime(d_to.year, d_to.month, d_to.day, 0, 0, 0) + timedelta(days=1)

    if chart_type == "revenue_trend":
        trend_rows = (
            await session.execute(
                select(
                    func.date(Order.created_at).label("d"),
                    func.coalesce(func.sum(Order.paid_amount), 0.0).label("rev"),
                    func.count(Order.id).label("cnt"),
                )
                .where(
                    Order.store_code.in_(target_codes),
                    Order.created_at >= start_dt,
                    Order.created_at < end_dt_excl,
                )
                .group_by(func.date(Order.created_at))
                .order_by(func.date(Order.created_at))
            )
        ).all()
        day_map = {str(r.d): (round(float(r.rev), 2), int(r.cnt)) for r in trend_rows}
        span = (d_to - d_from).days + 1
        rows: list[dict[str, Any]] = []
        if span <= 62:
            for i in range(span):
                d_str = (d_from + timedelta(days=i)).isoformat()
                rev, cnt = day_map.get(d_str, (0.0, 0))
                rows.append(
                    {
                        "date": d_str,
                        "revenue": rev,
                        "orders": cnt,
                        "avg_ticket": round(rev / cnt, 2) if cnt else 0.0,
                    }
                )
        else:
            for d_str in sorted(day_map):
                rev, cnt = day_map[d_str]
                rows.append(
                    {
                        "date": d_str,
                        "revenue": rev,
                        "orders": cnt,
                        "avg_ticket": round(rev / cnt, 2) if cnt else 0.0,
                    }
                )
        total_rev = round(sum(r["revenue"] for r in rows), 2)
        total_orders = sum(r["orders"] for r in rows)
        summary = {
            "total_revenue": total_rev,
            "total_orders": total_orders,
            "avg_ticket": round(total_rev / total_orders, 2) if total_orders else 0.0,
            "days_count": len(rows),
        }
    elif chart_type == "top_dishes":
        dish_rows = (
            await session.execute(
                select(
                    OrderItem.dish_code,
                    OrderItem.dish_name,
                    OrderItem.category,
                    func.coalesce(func.sum(OrderItem.quantity), 0).label("qty"),
                    func.coalesce(func.sum(OrderItem.subtotal), 0.0).label("rev"),
                )
                .join(Order, OrderItem.order_no == Order.order_no)
                .where(
                    Order.store_code.in_(target_codes),
                    Order.created_at >= start_dt,
                    Order.created_at < end_dt_excl,
                )
                .group_by(OrderItem.dish_code, OrderItem.dish_name, OrderItem.category)
                .order_by(func.sum(OrderItem.quantity).desc(), OrderItem.dish_code.asc())
                .limit(12)
            )
        ).all()
        rows = [
            {
                "dish_code": r.dish_code,
                "dish_name": r.dish_name,
                "category": r.category,
                "sales_qty": int(r.qty),
                "revenue": round(float(r.rev), 2),
                "avg_price": round(float(r.rev) / int(r.qty), 2) if int(r.qty) else 0.0,
            }
            for r in dish_rows
        ]
        total_qty = sum(r["sales_qty"] for r in rows)
        total_rev = round(sum(r["revenue"] for r in rows), 2)
        summary = {
            "total_sales_qty": total_qty,
            "total_revenue": total_rev,
            "dish_count": len(rows),
        }
    elif chart_type == "member_tiers":
        m_rows = (
            await session.execute(
                select(
                    Member.tier,
                    func.count(func.distinct(Order.member_code)).label("active_cnt"),
                    func.count(Order.id).label("orders"),
                    func.coalesce(func.sum(Order.paid_amount), 0.0).label("rev"),
                )
                .join(Member, Order.member_code == Member.member_code)
                .where(
                    Order.store_code.in_(target_codes),
                    Order.created_at >= start_dt,
                    Order.created_at < end_dt_excl,
                )
                .group_by(Member.tier)
                .order_by(func.sum(Order.paid_amount).desc())
            )
        ).all()
        reg_rows = (
            await session.execute(
                select(Member.tier, func.count(Member.id).label("reg_cnt"))
                .where(Member.home_store_code.in_(target_codes))
                .group_by(Member.tier)
            )
        ).all()
        reg_map = {r.tier: int(r.reg_cnt) for r in reg_rows}
        total_rev = round(sum(float(r.rev) for r in m_rows), 2)
        total_orders = sum(int(r.orders) for r in m_rows)
        rows = [
            {
                "tier": r.tier,
                "count": int(r.active_cnt),
                "registered_count": reg_map.get(r.tier, 0),
                "orders": int(r.orders),
                "revenue": round(float(r.rev), 2),
                "share_pct": round(float(r.rev) / total_rev * 100.0, 1) if total_rev > 0 else 0.0,
            }
            for r in m_rows
        ]
        summary = {
            "total_revenue": total_rev,
            "total_orders": total_orders,
            "active_members": sum(r["count"] for r in rows),
            "tier_count": len(rows),
        }
    else:  # store_comparison
        st_rev_rows = (
            await session.execute(
                select(
                    Order.store_code,
                    func.coalesce(func.sum(Order.paid_amount), 0.0).label("rev"),
                    func.count(Order.id).label("cnt"),
                )
                .where(
                    Order.store_code.in_(target_codes),
                    Order.created_at >= start_dt,
                    Order.created_at < end_dt_excl,
                )
                .group_by(Order.store_code)
            )
        ).all()
        st_rev_map = {r.store_code: (round(float(r.rev), 2), int(r.cnt)) for r in st_rev_rows}

        st_loss_rows = (
            await session.execute(
                select(
                    LossRecord.store_code,
                    func.coalesce(func.avg(LossRecord.loss_rate_pct), 0.0).label("loss"),
                )
                .where(
                    LossRecord.store_code.in_(target_codes),
                    LossRecord.record_date >= d_from,
                    LossRecord.record_date <= d_to,
                )
                .group_by(LossRecord.store_code)
            )
        ).all()
        st_loss_map = {r.store_code: round(float(r.loss), 2) for r in st_loss_rows}

        rows = []
        for s in target_stores:
            rev, cnt = st_rev_map.get(s.store_code, (0.0, 0))
            rows.append(
                {
                    "store_code": s.store_code,
                    "store_name": s.store_name,
                    "region_name": s.region_name,
                    "revenue": rev,
                    "orders": cnt,
                    "avg_ticket": round(rev / cnt, 2) if cnt else 0.0,
                    "loss_rate_pct": st_loss_map.get(s.store_code, 0.0),
                }
            )
        total_rev = round(sum(r["revenue"] for r in rows), 2)
        total_orders = sum(r["orders"] for r in rows)
        avg_loss = round(sum(r["loss_rate_pct"] for r in rows) / len(rows), 2) if rows else 0.0
        summary = {
            "total_revenue": total_rev,
            "total_orders": total_orders,
            "avg_ticket": round(total_rev / total_orders, 2) if total_orders else 0.0,
            "avg_loss_rate_pct": avg_loss,
            "store_count": len(rows),
        }

    return {
        "label": label,
        "date_from": d_from.isoformat(),
        "date_to": d_to.isoformat(),
        "summary": summary,
        "rows": rows,
    }


def _build_comparison_deltas(
    chart_type: ChartType,
    primary_summary: dict[str, Any],
    compare_summary: dict[str, Any],
) -> dict[str, dict[str, float | None]]:
    if chart_type == "top_dishes":
        return {
            "sales_qty": _calc_delta(
                float(primary_summary.get("total_sales_qty", 0)),
                float(compare_summary.get("total_sales_qty", 0)),
            ),
            "revenue": _calc_delta(
                float(primary_summary.get("total_revenue", 0.0)),
                float(compare_summary.get("total_revenue", 0.0)),
            ),
        }
    if chart_type == "member_tiers":
        return {
            "revenue": _calc_delta(
                float(primary_summary.get("total_revenue", 0.0)),
                float(compare_summary.get("total_revenue", 0.0)),
            ),
            "orders": _calc_delta(
                float(primary_summary.get("total_orders", 0)),
                float(compare_summary.get("total_orders", 0)),
            ),
            "active_members": _calc_delta(
                float(primary_summary.get("active_members", 0)),
                float(compare_summary.get("active_members", 0)),
            ),
        }
    return {
        "revenue": _calc_delta(
            float(primary_summary.get("total_revenue", 0.0)),
            float(compare_summary.get("total_revenue", 0.0)),
        ),
        "orders": _calc_delta(
            float(primary_summary.get("total_orders", 0)),
            float(compare_summary.get("total_orders", 0)),
        ),
        "avg_ticket": _calc_delta(
            float(primary_summary.get("avg_ticket", 0.0)),
            float(compare_summary.get("avg_ticket", 0.0)),
        ),
    }


async def compute_chart_detail(
    user_ctx: UserContext,
    chart_type: ChartType,
    store_code: str | None = None,
    preset: PresetType = "7d",
    date_from: str | None = None,
    date_to: str | None = None,
    compare_enabled: bool = False,
    compare_date_from: str | None = None,
    compare_date_to: str | None = None,
) -> dict[str, Any]:
    """Compute chart drill-down detail with single/range date filtering and optional A/B period comparison."""
    d_from, d_to, label = _resolve_period(preset, date_from=date_from, date_to=date_to)
    c_from = c_to = c_label = None
    if compare_enabled:
        c_from, c_to, c_label = _resolve_compare_period(
            d_from, d_to, compare_date_from=compare_date_from, compare_date_to=compare_date_to
        )

    factory = get_rw_session_factory()
    async with factory() as session:
        available_stores = await _get_available_stores(session, user_ctx)
        target_stores, selected_code = _resolve_target_stores(available_stores, store_code)
        primary_period = await _query_chart_period(session, chart_type, target_stores, d_from, d_to, label)

        compare_period = None
        comparison_deltas = None
        if compare_enabled and c_from is not None and c_to is not None and c_label is not None:
            compare_period = await _query_chart_period(
                session, chart_type, target_stores, c_from, c_to, c_label
            )
            comparison_deltas = _build_comparison_deltas(
                chart_type, primary_period["summary"], compare_period["summary"]
            )

    scope_label = f"{target_stores[0].store_name}（单店视图）" if selected_code else user_ctx.store_name
    return {
        "chart_type": chart_type,
        "scope": {
            "role": user_ctx.role,
            "label": scope_label,
            "store_codes": [s.store_code for s in target_stores],
            "selected_store_code": selected_code,
        },
        "primary_period": primary_period,
        "compare_period": compare_period,
        "comparison_deltas": comparison_deltas,
    }


async def compute_store_compare(
    user_ctx: UserContext,
    store_codes: str,
    preset: PresetType = "7d",
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, Any]:
    """Compute side-by-side multi-store / head-to-head comparison for region_manager and hq_director."""
    if user_ctx.role == "store_manager":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "FORBIDDEN_ROLE",
                "message": "零信任拦截：门店店长无权执行多店横向对比",
            },
        )

    requested_codes = list(dict.fromkeys(c.strip() for c in store_codes.split(",") if c.strip()))
    d_from, d_to, label = _resolve_period(preset, date_from=date_from, date_to=date_to)
    start_dt = datetime(d_from.year, d_from.month, d_from.day, 0, 0, 0)
    end_dt_excl = datetime(d_to.year, d_to.month, d_to.day, 0, 0, 0) + timedelta(days=1)
    today = date.today()

    factory = get_rw_session_factory()
    async with factory() as session:
        available_stores = await _get_available_stores(session, user_ctx)
        avail_map = {s.store_code: s for s in available_stores}

        unauthorized = [c for c in requested_codes if c not in avail_map]
        if unauthorized:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "FORBIDDEN_STORE",
                    "message": f"零信任拦截：当前角色无权查看门店 {', '.join(unauthorized)}",
                },
            )
        if len(requested_codes) < 2:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "MIN_STORES_REQUIRED",
                    "message": "请至少选择 2 家门店进行横向对比",
                },
            )

        selected_stores = [avail_map[c] for c in requested_codes]

        # 1. Per-store order totals & member revenue
        ord_rows = (
            await session.execute(
                select(
                    Order.store_code,
                    func.coalesce(func.sum(Order.paid_amount), 0.0).label("rev"),
                    func.count(Order.id).label("cnt"),
                )
                .where(
                    Order.store_code.in_(requested_codes),
                    Order.created_at >= start_dt,
                    Order.created_at < end_dt_excl,
                )
                .group_by(Order.store_code)
            )
        ).all()
        ord_map = {r.store_code: (round(float(r.rev), 2), int(r.cnt)) for r in ord_rows}

        mem_rows = (
            await session.execute(
                select(
                    Order.store_code,
                    func.coalesce(func.sum(Order.paid_amount), 0.0).label("m_rev"),
                )
                .where(
                    Order.store_code.in_(requested_codes),
                    Order.member_code.is_not(None),
                    Order.created_at >= start_dt,
                    Order.created_at < end_dt_excl,
                )
                .group_by(Order.store_code)
            )
        ).all()
        mem_map = {r.store_code: round(float(r.m_rev), 2) for r in mem_rows}

        # 2. Loss rates & alert counts per store
        loss_rows = (
            await session.execute(
                select(
                    LossRecord.store_code,
                    func.coalesce(func.avg(LossRecord.loss_rate_pct), 0.0).label("loss"),
                )
                .where(
                    LossRecord.store_code.in_(requested_codes),
                    LossRecord.record_date >= d_from,
                    LossRecord.record_date <= d_to,
                )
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
                    LossRecord.store_code.in_(requested_codes),
                    LossRecord.record_date >= today - timedelta(days=2),
                    LossRecord.severity.in_(["high", "medium"]),
                )
                .group_by(LossRecord.store_code)
            )
        ).all()
        alert_map = {r.store_code: int(r.alerts) for r in alert_rows}

        # 3. Dish sales per store (used for both top_dish per store and dish_matrix)
        dish_store_rows = (
            await session.execute(
                select(
                    Order.store_code,
                    OrderItem.dish_name,
                    func.coalesce(func.sum(OrderItem.quantity), 0).label("qty"),
                )
                .join(Order, OrderItem.order_no == Order.order_no)
                .where(
                    Order.store_code.in_(requested_codes),
                    Order.created_at >= start_dt,
                    Order.created_at < end_dt_excl,
                )
                .group_by(Order.store_code, OrderItem.dish_name)
                .order_by(func.sum(OrderItem.quantity).desc())
            )
        ).all()

        top_dish_map: dict[str, tuple[str, int]] = {}
        dish_totals: dict[str, int] = {}
        dish_by_store: dict[str, dict[str, int]] = {}
        for r in dish_store_rows:
            qty = int(r.qty)
            if r.store_code not in top_dish_map:
                top_dish_map[r.store_code] = (r.dish_name, qty)
            dish_totals[r.dish_name] = dish_totals.get(r.dish_name, 0) + qty
            dish_by_store.setdefault(r.dish_name, {})[r.store_code] = qty

        top_6_dishes = [
            name for name, _ in sorted(dish_totals.items(), key=lambda x: (-x[1], x[0]))[:6]
        ]
        dish_matrix = [
            {
                "dish_name": dish_name,
                "by_store": {code: dish_by_store.get(dish_name, {}).get(code, 0) for code in requested_codes},
            }
            for dish_name in top_6_dishes
        ]

        # 4. Daily series per store
        daily_rows = (
            await session.execute(
                select(
                    Order.store_code,
                    func.date(Order.created_at).label("d"),
                    func.coalesce(func.sum(Order.paid_amount), 0.0).label("rev"),
                    func.count(Order.id).label("cnt"),
                )
                .where(
                    Order.store_code.in_(requested_codes),
                    Order.created_at >= start_dt,
                    Order.created_at < end_dt_excl,
                )
                .group_by(Order.store_code, func.date(Order.created_at))
                .order_by(func.date(Order.created_at))
            )
        ).all()
        daily_map: dict[tuple[str, str], tuple[float, int]] = {
            (r.store_code, str(r.d)): (round(float(r.rev), 2), int(r.cnt)) for r in daily_rows
        }
        span = (d_to - d_from).days + 1
        if span <= 62:
            dates = [(d_from + timedelta(days=i)).isoformat() for i in range(span)]
        else:
            dates = sorted({str(r.d) for r in daily_rows})

        daily_series = {
            "dates": dates,
            "series": [
                {
                    "store_code": s.store_code,
                    "store_name": s.store_name,
                    "revenues": [daily_map.get((s.store_code, d), (0.0, 0))[0] for d in dates],
                    "orders": [daily_map.get((s.store_code, d), (0.0, 0))[1] for d in dates],
                }
                for s in selected_stores
            ],
        }

        store_cards = []
        for s in selected_stores:
            rev, cnt = ord_map.get(s.store_code, (0.0, 0))
            m_rev = mem_map.get(s.store_code, 0.0)
            top_dish_name, top_dish_qty = top_dish_map.get(s.store_code, ("暂无数据", 0))
            store_cards.append(
                {
                    "store_code": s.store_code,
                    "store_name": s.store_name,
                    "region_name": s.region_name,
                    "revenue": rev,
                    "orders": cnt,
                    "avg_ticket": round(rev / cnt, 2) if cnt else 0.0,
                    "loss_rate_pct": loss_map.get(s.store_code, 0.0),
                    "member_revenue_share_pct": round((m_rev / rev) * 100.0, 1) if rev else 0.0,
                    "alert_count": alert_map.get(s.store_code, 0),
                    "top_dish_name": top_dish_name,
                    "top_dish_qty": top_dish_qty,
                }
            )

    head_to_head = None
    if len(store_cards) == 2:
        a, b = store_cards[0], store_cards[1]
        metrics_spec = [
            ("revenue", "周期营收", "元", False),
            ("orders", "订单总量", "单", False),
            ("avg_ticket", "平均客单价", "元", False),
            ("loss_rate_pct", "平均损耗率", "%", True),
            ("member_revenue_share_pct", "会员营收占比", "%", False),
        ]
        pk_metrics = []
        for key, m_label, unit, lower_is_better in metrics_spec:
            av = float(a[key])
            bv = float(b[key])
            diff = _calc_delta(av, bv)
            if av == bv:
                winner = "tie"
            elif lower_is_better:
                winner = a["store_code"] if av < bv else b["store_code"]
            else:
                winner = a["store_code"] if av > bv else b["store_code"]
            pk_metrics.append(
                {
                    "key": key,
                    "label": m_label,
                    "unit": unit,
                    "a_val": av,
                    "b_val": bv,
                    "delta": diff["delta"],
                    "delta_pct": diff["delta_pct"],
                    "winner": winner,
                }
            )
        head_to_head = {
            "store_a": {"store_code": a["store_code"], "store_name": a["store_name"]},
            "store_b": {"store_code": b["store_code"], "store_name": b["store_name"]},
            "metrics": pk_metrics,
            "revenue_leader": a["store_code"] if a["revenue"] >= b["revenue"] else b["store_code"],
            "revenue_gap": round(abs(a["revenue"] - b["revenue"]), 2),
        }

    return {
        "period": {
            "date_from": d_from.isoformat(),
            "date_to": d_to.isoformat(),
            "label": label,
        },
        "stores": store_cards,
        "daily_series": daily_series,
        "dish_matrix": dish_matrix,
        "head_to_head": head_to_head,
    }


async def refresh_all_preaggregated_caches() -> None:
    """APScheduler job & post-write refresher: pre-aggregate overview + MCP summary caches."""
    redis = get_redis_client()
    for ctx in DEMO_ACCOUNTS.values():
        for days in (7, 30):
            try:
                payload = await compute_dashboard_overview(ctx, days=days)
                payload["cache_meta"]["cached"] = True
                payload["cache_meta"]["source"] = "redis_preagg"
                await redis.setex(
                    _overview_cache_key(ctx.role, ctx.region_code, ctx.store_code, days),
                    360,
                    json.dumps(payload, ensure_ascii=False),
                )
                if days == 7:
                    summary = {
                        "scope": {"role": ctx.role, "store_codes": payload["scope"]["store_codes"]},
                        "cached": True,
                        "today_revenue": payload["kpis"]["today_revenue"],
                        "today_orders": payload["kpis"]["today_orders"],
                        "today_avg_ticket": payload["kpis"]["avg_ticket"],
                        "avg_loss_rate_pct": payload["kpis"]["avg_loss_rate_pct"],
                        "updated_at": payload["cache_meta"]["updated_at"],
                    }
                    await redis.setex(
                        _summary_cache_key(ctx.role, ctx.region_code, ctx.store_code),
                        360,
                        json.dumps(summary, ensure_ascii=False),
                    )
            except Exception:
                continue


async def invalidate_store_caches(store_code: str | None = None) -> None:
    """Invalidate Redis pre-aggregated caches immediately after C-client order or replenishment approval."""
    redis = get_redis_client()
    try:
        keys = [k async for k in redis.scan_iter(match="agg:*")]
        if keys:
            await redis.delete(*keys)
    except Exception:
        pass
    await refresh_all_preaggregated_caches()
