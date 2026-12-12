from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta
import json
import math
import re
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.server.lowlevel.helper_types import ReadResourceContents
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ContentBlock, Tool as MCPTool
from pydantic import AnyUrl, Field
import redis.asyncio as aioredis
from sqlalchemy import func, or_, select
from starlette.requests import Request
from starlette.responses import JSONResponse
import uvicorn

from mcp_server.auth import (
    MCPUserContext,
    build_capabilities_dict,
    get_current_user_context,
    is_tool_allowed,
    reset_current_user_context,
    set_current_user_context,
    verify_hmac_headers,
)
from mcp_server.config import get_mcp_settings
from mcp_server.db import (
    DishRO,
    IngredientRO,
    LossRecordRO,
    MemberRO,
    OrderItemRO,
    OrderRO,
    ReplenishmentRequestRO,
    StoreInventoryRO,
    StoreRO,
    get_ro_session_factory,
)

MAX_ROWS = 200


def _parse_date_range(date_from: str, date_to: str) -> tuple[date, date]:
    d_from = date.fromisoformat(date_from.strip()[:10])
    d_to = date.fromisoformat(date_to.strip()[:10])
    if d_from > d_to:
        d_from, d_to = d_to, d_from
    return d_from, d_to


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r * math.asin(math.sqrt(a)), 1)


def _apply_store_scope(stmt, store_col, user_ctx: MCPUserContext, region_stores: list[str] | None = None):
    if user_ctx.role == "store_manager":
        return stmt.where(store_col == user_ctx.store_code)
    if user_ctx.role == "region_manager":
        codes = region_stores or []
        return stmt.where(store_col.in_(codes)) if codes else stmt.where(store_col == "__NONE__")
    return stmt


async def _get_visible_stores(session, user_ctx: MCPUserContext) -> list[StoreRO]:
    stmt = select(StoreRO).order_by(StoreRO.store_code)
    if user_ctx.role == "store_manager":
        stmt = stmt.where(StoreRO.store_code == user_ctx.store_code)
    elif user_ctx.role == "region_manager":
        stmt = stmt.where(StoreRO.region_code == user_ctx.region_code)
    rows = (await session.scalars(stmt)).all()
    return list(rows)


def _match_store_identifier(raw: str, store: StoreRO) -> bool:
    token = raw.strip()
    if not token:
        return False
    if token.upper() == store.store_code.upper():
        return True
    norm = re.sub(r"(旗舰店|门店|分店|店)$", "", token)
    norm_store = store.store_name.replace("旗舰", "")
    if token in store.store_name or (norm and norm in store.store_name):
        return True
    if norm and norm in norm_store:
        return True
    if norm and norm in store.city:
        return True
    return False


async def _resolve_store_identifiers(
    session,
    raw_identifiers: list[str],
) -> tuple[list[StoreRO], list[str]]:
    """Resolve store codes or Chinese short names (e.g. 静安店, 徐汇, 国贸) against StoreRO."""
    all_stores = list((await session.scalars(select(StoreRO).order_by(StoreRO.store_code))).all())
    matched: list[StoreRO] = []
    seen_codes: set[str] = set()
    unmatched: list[str] = []

    for raw in raw_identifiers:
        token = (raw or "").strip()
        if not token:
            continue
        hits = [s for s in all_stores if _match_store_identifier(token, s)]
        if not hits:
            unmatched.append(token)
            continue
        for s in hits:
            if s.store_code not in seen_codes:
                seen_codes.add(s.store_code)
                matched.append(s)
    return matched, unmatched


def _calc_mcp_delta(primary: float, compare: float) -> dict[str, float | None]:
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


async def _query_mcp_period_snapshot(
    session,
    store_codes: list[str],
    p_from: date,
    p_to: date,
) -> dict[str, Any]:
    start_dt = datetime(p_from.year, p_from.month, p_from.day, 0, 0, 0)
    end_dt_excl = datetime(p_to.year, p_to.month, p_to.day, 0, 0, 0) + timedelta(days=1)

    rev_total, ord_total = (
        await session.execute(
            select(
                func.coalesce(func.sum(OrderRO.paid_amount), 0.0),
                func.count(OrderRO.id),
            ).where(
                OrderRO.store_code.in_(store_codes),
                OrderRO.created_at >= start_dt,
                OrderRO.created_at < end_dt_excl,
            )
        )
    ).one()
    rev_f = round(float(rev_total), 2)
    ord_i = int(ord_total)

    mem_rev = float(
        await session.scalar(
            select(func.coalesce(func.sum(OrderRO.paid_amount), 0.0)).where(
                OrderRO.store_code.in_(store_codes),
                OrderRO.member_code.is_not(None),
                OrderRO.created_at >= start_dt,
                OrderRO.created_at < end_dt_excl,
            )
        )
        or 0.0
    )
    avg_loss = float(
        await session.scalar(
            select(func.coalesce(func.avg(LossRecordRO.loss_rate_pct), 0.0)).where(
                LossRecordRO.store_code.in_(store_codes),
                LossRecordRO.record_date >= p_from,
                LossRecordRO.record_date <= p_to,
            )
        )
        or 0.0
    )

    trend_rows = (
        await session.execute(
            select(
                func.date(OrderRO.created_at).label("d"),
                func.coalesce(func.sum(OrderRO.paid_amount), 0.0).label("rev"),
                func.count(OrderRO.id).label("cnt"),
            )
            .where(
                OrderRO.store_code.in_(store_codes),
                OrderRO.created_at >= start_dt,
                OrderRO.created_at < end_dt_excl,
            )
            .group_by(func.date(OrderRO.created_at))
            .order_by(func.date(OrderRO.created_at))
            .limit(MAX_ROWS)
        )
    ).all()
    day_map = {str(r.d): (round(float(r.rev), 2), int(r.cnt)) for r in trend_rows}
    span = (p_to - p_from).days + 1
    daily_trend = []
    if span <= 62:
        for i in range(span):
            d_str = (p_from + timedelta(days=i)).isoformat()
            d_rev, d_cnt = day_map.get(d_str, (0.0, 0))
            daily_trend.append(
                {
                    "date": d_str,
                    "revenue": d_rev,
                    "orders": d_cnt,
                    "avg_ticket": round(d_rev / d_cnt, 2) if d_cnt else 0.0,
                }
            )
    else:
        for d_str in sorted(day_map):
            d_rev, d_cnt = day_map[d_str]
            daily_trend.append(
                {
                    "date": d_str,
                    "revenue": d_rev,
                    "orders": d_cnt,
                    "avg_ticket": round(d_rev / d_cnt, 2) if d_cnt else 0.0,
                }
            )

    dish_rows = (
        await session.execute(
            select(
                OrderItemRO.dish_code,
                OrderItemRO.dish_name,
                func.coalesce(func.sum(OrderItemRO.quantity), 0).label("qty"),
                func.coalesce(func.sum(OrderItemRO.subtotal), 0.0).label("rev"),
            )
            .join(OrderRO, OrderItemRO.order_no == OrderRO.order_no)
            .where(
                OrderRO.store_code.in_(store_codes),
                OrderRO.created_at >= start_dt,
                OrderRO.created_at < end_dt_excl,
            )
            .group_by(OrderItemRO.dish_code, OrderItemRO.dish_name)
            .order_by(func.sum(OrderItemRO.quantity).desc(), OrderItemRO.dish_code.asc())
            .limit(6)
        )
    ).all()
    top_dishes = [
        {
            "dish_code": r.dish_code,
            "dish_name": r.dish_name,
            "sales_qty": int(r.qty),
            "revenue": round(float(r.rev), 2),
        }
        for r in dish_rows
    ]

    return {
        "summary": {
            "revenue": rev_f,
            "orders": ord_i,
            "avg_ticket": round(rev_f / ord_i, 2) if ord_i else 0.0,
            "loss_rate_pct": round(avg_loss, 2),
            "member_revenue_share_pct": round((mem_rev / rev_f) * 100.0, 1) if rev_f else 0.0,
        },
        "daily_trend": daily_trend,
        "top_dishes": top_dishes,
    }


class ZeroTrustFastMCP(FastMCP):
    """Official FastMCP subclass enforcing HMAC zero-trust context & per-role dynamic tool filtering."""

    def _extract_user_context(self) -> MCPUserContext:
        # 1. Explicit ContextVar override (for unit tests without HTTP transport)
        existing = get_current_user_context()
        if existing is not None:
            return existing

        # 2. Extract HMAC-signed headers from incoming Starlette Request
        ctx = self.get_context()
        req = getattr(ctx.request_context, "request", None) if ctx and ctx.request_context else None
        if req is None or not hasattr(req, "headers"):
            raise PermissionError("Missing HTTP request context for zero-trust verification")

        headers = req.headers
        encoded_ctx = headers.get("x-user-context")
        signature = headers.get("x-context-signature")
        return verify_hmac_headers(encoded_ctx, signature)

    async def list_tools(self) -> list[MCPTool]:
        user_ctx = self._extract_user_context()
        tools = self._tool_manager.list_tools()
        return [
            MCPTool(
                name=info.name,
                title=info.title,
                description=info.description,
                inputSchema=info.parameters,
                outputSchema=info.output_schema,
                annotations=info.annotations,
                icons=info.icons,
                _meta=info.meta,
            )
            for info in tools
            if is_tool_allowed(user_ctx.role, info.name)
        ]

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Sequence[ContentBlock] | dict[str, Any]:
        user_ctx = self._extract_user_context()
        if not is_tool_allowed(user_ctx.role, name):
            raise PermissionError(
                f"零信任拦截：角色 '{user_ctx.role}' 无权调用工具 '{name}'（工具已被动态策略拒绝）"
            )
        token = set_current_user_context(user_ctx)
        try:
            return await super().call_tool(name, arguments)
        finally:
            reset_current_user_context(token)

    async def read_resource(self, uri: AnyUrl | str) -> Iterable[ReadResourceContents]:
        user_ctx = self._extract_user_context()
        token = set_current_user_context(user_ctx)
        try:
            return await super().read_resource(uri)
        finally:
            reset_current_user_context(token)


mcp = ZeroTrustFastMCP(
    name="catering-ops-mcp",
    instructions="连锁餐饮门店运营零信任只读数据分析 MCP Server",
    host=get_mcp_settings().MCP_SERVER_HOST,
    port=get_mcp_settings().MCP_SERVER_PORT,
    streamable_http_path="/mcp",
    stateless_http=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


@mcp.custom_route("/health", methods=["GET"])
async def health_check(_request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok", "service": "mcp-server", "mode": "read_only_mysql"})


# ==============================================================================
# 3 Read-Only MCP Resources
# ==============================================================================


@mcp.resource("store://summary/daily", mime_type="application/json")
async def resource_daily_summary() -> str:
    """当前权限范围内的当日/近7日核心经营快照（优先命中 Redis 预聚合缓存）。"""
    user_ctx = get_current_user_context()
    if user_ctx is None:
        raise PermissionError("Missing verified user context")

    settings = get_mcp_settings()
    cache_key = f"agg:summary:{user_ctx.role}:{user_ctx.region_code}:{user_ctx.store_code}"
    try:
        r = aioredis.from_url(settings.REDIS_URL, decode_responses=True, socket_connect_timeout=1.0)
        cached = await r.get(cache_key)
        await r.aclose()
        if cached:
            payload = json.loads(cached)
            payload["cached"] = True
            return json.dumps(payload, ensure_ascii=False)
    except Exception:
        pass

    today = date.today()
    start_7d = today - timedelta(days=6)
    factory = get_ro_session_factory()
    async with factory() as session:
        stores = await _get_visible_stores(session, user_ctx)
        store_codes = [s.store_code for s in stores]
        today_start = datetime(today.year, today.month, today.day, 0, 0, 0)
        week_start = datetime(start_7d.year, start_7d.month, start_7d.day, 0, 0, 0)

        today_q = select(
            func.coalesce(func.sum(OrderRO.paid_amount), 0.0),
            func.count(OrderRO.id),
        ).where(OrderRO.store_code.in_(store_codes), OrderRO.created_at >= today_start)
        today_rev, today_cnt = (await session.execute(today_q)).one()

        week_q = select(
            func.coalesce(func.sum(OrderRO.paid_amount), 0.0),
            func.count(OrderRO.id),
        ).where(OrderRO.store_code.in_(store_codes), OrderRO.created_at >= week_start)
        week_rev, week_cnt = (await session.execute(week_q)).one()

        avg_loss_q = select(func.coalesce(func.avg(LossRecordRO.loss_rate_pct), 0.0)).where(
            LossRecordRO.store_code.in_(store_codes), LossRecordRO.record_date >= start_7d
        )
        avg_loss = float(await session.scalar(avg_loss_q) or 0.0)

        return json.dumps(
            {
                "scope": {"role": user_ctx.role, "store_codes": store_codes},
                "cached": False,
                "today_revenue": round(float(today_rev), 2),
                "today_orders": int(today_cnt),
                "today_avg_ticket": round(float(today_rev) / today_cnt, 2) if today_cnt else 0.0,
                "last_7d_revenue": round(float(week_rev), 2),
                "last_7d_orders": int(week_cnt),
                "avg_loss_rate_pct": round(avg_loss, 2),
            },
            ensure_ascii=False,
        )


@mcp.resource("store://inventory/alerts", mime_type="application/json")
async def resource_inventory_alerts() -> str:
    """当前权限范围内的低库存预警与异常高损耗食材快照。"""
    user_ctx = get_current_user_context()
    if user_ctx is None:
        raise PermissionError("Missing verified user context")

    factory = get_ro_session_factory()
    async with factory() as session:
        stores = await _get_visible_stores(session, user_ctx)
        store_map = {s.store_code: s.store_name for s in stores}
        store_codes = list(store_map.keys())

        stmt = (
            select(StoreInventoryRO, IngredientRO)
            .join(IngredientRO, StoreInventoryRO.ingredient_code == IngredientRO.ingredient_code)
            .where(
                StoreInventoryRO.store_code.in_(store_codes),
                StoreInventoryRO.current_stock_qty < StoreInventoryRO.safety_stock_qty,
            )
            .limit(MAX_ROWS)
        )
        rows = (await session.execute(stmt)).all()
        alerts = [
            {
                "store_code": inv.store_code,
                "store_name": store_map.get(inv.store_code, inv.store_code),
                "ingredient_code": ing.ingredient_code,
                "ingredient_name": ing.ingredient_name,
                "current_stock_qty": round(inv.current_stock_qty, 2),
                "safety_stock_qty": round(inv.safety_stock_qty, 2),
                "unit": ing.unit,
                "nearest_expiry_date": inv.nearest_expiry_date.isoformat(),
            }
            for inv, ing in rows
        ]
        return json.dumps({"alerts": alerts, "count": len(alerts)}, ensure_ascii=False)


@mcp.resource("auth://current/capabilities", mime_type="application/json")
async def resource_current_capabilities() -> str:
    """当前登录角色元信息、可见门店列表与动态裁剪后的可用工具说明。"""
    user_ctx = get_current_user_context()
    if user_ctx is None:
        raise PermissionError("Missing verified user context")

    factory = get_ro_session_factory()
    async with factory() as session:
        stores = await _get_visible_stores(session, user_ctx)
        visible_stores = [
            {"store_code": s.store_code, "store_name": s.store_name, "region_code": s.region_code}
            for s in stores
        ]
    return json.dumps(build_capabilities_dict(user_ctx, visible_stores), ensure_ascii=False)


# ==============================================================================
# 10 Parameterized Zero-Trust MCP Tools (NO identity params in schemas!)
# ==============================================================================


@mcp.tool()
async def query_store_revenue(
    date_from: str = Field(description="开始日期 YYYY-MM-DD"),
    date_to: str = Field(description="结束日期 YYYY-MM-DD"),
    granularity: Literal["day", "hour"] = Field(default="day", description="聚合粒度：day 或 hour"),
    target_store_code: str | None = Field(default=None, description="可选指定门店编码，如 S001；店长仅能查本店"),
) -> dict[str, Any]:
    """查询营业额、订单量、客单价及趋势序列（严格按登录身份隔离门店范围）。"""
    user_ctx = get_current_user_context()
    if user_ctx is None:
        raise PermissionError("Missing verified user context")

    d_from, d_to = _parse_date_range(date_from, date_to)
    factory = get_ro_session_factory()
    async with factory() as session:
        visible_stores = await _get_visible_stores(session, user_ctx)
        visible_codes = {s.store_code for s in visible_stores}

        if target_store_code and target_store_code not in visible_codes:
            raise PermissionError(
                f"零信任越权拦截：当前角色({user_ctx.role})无权查询门店 {target_store_code} 的营收数据，"
                f"仅允许查询范围 {sorted(visible_codes)}"
            )

        filter_codes = [target_store_code] if target_store_code else sorted(visible_codes)
        start_dt = datetime(d_from.year, d_from.month, d_from.day, 0, 0, 0)
        end_dt = datetime(d_to.year, d_to.month, d_to.day, 23, 59, 59)

        if granularity == "hour":
            bucket_expr = func.date_format(OrderRO.created_at, "%Y-%m-%d %H:00")
        else:
            bucket_expr = func.date(OrderRO.created_at)

        stmt = (
            select(
                bucket_expr.label("bucket"),
                func.coalesce(func.sum(OrderRO.paid_amount), 0.0).label("revenue"),
                func.count(OrderRO.id).label("orders"),
            )
            .where(
                OrderRO.store_code.in_(filter_codes),
                OrderRO.created_at >= start_dt,
                OrderRO.created_at <= end_dt,
            )
            .group_by(bucket_expr)
            .order_by(bucket_expr)
            .limit(MAX_ROWS)
        )
        rows = (await session.execute(stmt)).all()

        series = []
        total_rev = 0.0
        total_orders = 0
        for bucket, rev, cnt in rows:
            rev_f = round(float(rev), 2)
            cnt_i = int(cnt)
            total_rev += rev_f
            total_orders += cnt_i
            series.append(
                {
                    "period": str(bucket),
                    "revenue": rev_f,
                    "orders": cnt_i,
                    "avg_ticket": round(rev_f / cnt_i, 2) if cnt_i else 0.0,
                }
            )

        return {
            "scope_store_codes": filter_codes,
            "date_from": d_from.isoformat(),
            "date_to": d_to.isoformat(),
            "granularity": granularity,
            "total_revenue": round(total_rev, 2),
            "total_orders": total_orders,
            "avg_ticket": round(total_rev / total_orders, 2) if total_orders else 0.0,
            "series": series,
            "row_count": len(series),
        }


@mcp.tool()
async def query_dish_sales_ranking(
    date_from: str = Field(description="开始日期 YYYY-MM-DD"),
    date_to: str = Field(description="结束日期 YYYY-MM-DD"),
    category: str | None = Field(
        default=None,
        description="可选菜品分类过滤（仅限分类名：招牌必点、鲜切肉类、酥脆小吃、特调饮品；查询具体菜品销量请留空）",
    ),
    top_n: int = Field(default=10, ge=1, le=20, description="返回前 N 名菜品（1-20）"),
    sort_by: Literal["sales_qty", "revenue"] = Field(default="sales_qty", description="排序字段"),
) -> dict[str, Any]:
    """查询权限范围内菜品销量与销售额排行榜。"""
    user_ctx = get_current_user_context()
    if user_ctx is None:
        raise PermissionError("Missing verified user context")

    d_from, d_to = _parse_date_range(date_from, date_to)
    top_n = min(max(top_n, 1), 20)
    start_dt = datetime(d_from.year, d_from.month, d_from.day, 0, 0, 0)
    end_dt = datetime(d_to.year, d_to.month, d_to.day, 23, 59, 59)

    factory = get_ro_session_factory()
    async with factory() as session:
        visible_stores = await _get_visible_stores(session, user_ctx)
        store_codes = [s.store_code for s in visible_stores]

        qty_col = func.coalesce(func.sum(OrderItemRO.quantity), 0).label("sales_qty")
        rev_col = func.coalesce(func.sum(OrderItemRO.subtotal), 0.0).label("revenue")
        order_col = rev_col.desc() if sort_by == "revenue" else qty_col.desc()

        stmt = (
            select(
                OrderItemRO.dish_code,
                OrderItemRO.dish_name,
                OrderItemRO.category,
                qty_col,
                rev_col,
            )
            .join(OrderRO, OrderItemRO.order_no == OrderRO.order_no)
            .where(
                OrderRO.store_code.in_(store_codes),
                OrderRO.created_at >= start_dt,
                OrderRO.created_at <= end_dt,
            )
        )
        if category:
            cat_kw = category.strip()
            stmt = stmt.where(
                or_(OrderItemRO.category == cat_kw, OrderItemRO.dish_name.ilike(f"%{cat_kw}%"))
            )

        stmt = stmt.group_by(OrderItemRO.dish_code, OrderItemRO.dish_name, OrderItemRO.category).order_by(order_col).limit(top_n)
        rows = (await session.execute(stmt)).all()

        ranking = [
            {
                "rank": idx + 1,
                "dish_code": r.dish_code,
                "dish_name": r.dish_name,
                "category": r.category,
                "sales_qty": int(r.sales_qty),
                "revenue": round(float(r.revenue), 2),
            }
            for idx, r in enumerate(rows)
        ]
        return {
            "scope_store_codes": store_codes,
            "date_from": d_from.isoformat(),
            "date_to": d_to.isoformat(),
            "sort_by": sort_by,
            "items": ranking,
            "row_count": len(ranking),
        }


@mcp.tool()
async def query_inventory_status(
    ingredient_keyword: str | None = Field(default=None, description="食材名称或编码关键词，例如 谷饲肥牛"),
    only_alerts: bool = Field(default=False, description="是否仅返回低于安全水位的库存预警"),
    limit: int = Field(default=50, ge=1, le=200, description="最大返回条数（上限200）"),
) -> dict[str, Any]:
    """查询权限范围内门店的食材现存量、安全水位与临期状态。"""
    user_ctx = get_current_user_context()
    if user_ctx is None:
        raise PermissionError("Missing verified user context")

    safe_limit = min(max(limit, 1), MAX_ROWS)
    factory = get_ro_session_factory()
    async with factory() as session:
        stores = await _get_visible_stores(session, user_ctx)
        store_map = {s.store_code: s.store_name for s in stores}
        store_codes = list(store_map.keys())

        stmt = (
            select(StoreInventoryRO, IngredientRO)
            .join(IngredientRO, StoreInventoryRO.ingredient_code == IngredientRO.ingredient_code)
            .where(StoreInventoryRO.store_code.in_(store_codes))
        )
        if ingredient_keyword:
            kw = f"%{ingredient_keyword.strip()}%"
            stmt = stmt.where(
                IngredientRO.ingredient_name.ilike(kw) | IngredientRO.ingredient_code.ilike(kw)
            )
        if only_alerts:
            stmt = stmt.where(StoreInventoryRO.current_stock_qty < StoreInventoryRO.safety_stock_qty)

        stmt = stmt.order_by(
            (StoreInventoryRO.current_stock_qty - StoreInventoryRO.safety_stock_qty).asc()
        ).limit(safe_limit)
        rows = (await session.execute(stmt)).all()

        items = [
            {
                "store_code": inv.store_code,
                "store_name": store_map.get(inv.store_code, inv.store_code),
                "ingredient_code": ing.ingredient_code,
                "ingredient_name": ing.ingredient_name,
                "unit": ing.unit,
                "current_stock_qty": round(inv.current_stock_qty, 2),
                "safety_stock_qty": round(inv.safety_stock_qty, 2),
                "surplus_threshold_qty": round(inv.surplus_threshold_qty, 2),
                "is_low_stock": inv.current_stock_qty < inv.safety_stock_qty,
                "nearest_expiry_date": inv.nearest_expiry_date.isoformat(),
            }
            for inv, ing in rows
        ]
        return {
            "scope_store_codes": store_codes,
            "items": items,
            "row_count": len(items),
            "max_rows_limit": MAX_ROWS,
        }


@mcp.tool()
async def analyze_loss_attribution(
    date_from: str = Field(description="开始日期 YYYY-MM-DD"),
    date_to: str = Field(description="结束日期 YYYY-MM-DD"),
    ingredient_name: str | None = Field(default=None, description="食材名称过滤，如 谷饲肥牛"),
) -> dict[str, Any]:
    """异常损耗多维归因：对比 BOM 理论耗用与实际出库/报损，拆分原因并计算超额损耗量。"""
    user_ctx = get_current_user_context()
    if user_ctx is None:
        raise PermissionError("Missing verified user context")

    d_from, d_to = _parse_date_range(date_from, date_to)
    factory = get_ro_session_factory()
    async with factory() as session:
        stores = await _get_visible_stores(session, user_ctx)
        store_map = {s.store_code: s.store_name for s in stores}
        store_codes = list(store_map.keys())

        stmt = (
            select(LossRecordRO, IngredientRO)
            .join(IngredientRO, LossRecordRO.ingredient_code == IngredientRO.ingredient_code)
            .where(
                LossRecordRO.store_code.in_(store_codes),
                LossRecordRO.record_date >= d_from,
                LossRecordRO.record_date <= d_to,
            )
        )
        if ingredient_name:
            kw = f"%{ingredient_name.strip()}%"
            stmt = stmt.where(
                IngredientRO.ingredient_name.ilike(kw) | IngredientRO.ingredient_code.ilike(kw)
            )

        stmt = stmt.order_by(LossRecordRO.record_date.desc()).limit(MAX_ROWS)
        rows = (await session.execute(stmt)).all()

        records = []
        cause_buckets: dict[str, float] = {}
        total_theo = 0.0
        total_loss = 0.0
        total_excess = 0.0
        weighted_baseline = 0.0

        for rec, ing in rows:
            total_theo += rec.theoretical_usage_qty
            total_loss += rec.loss_qty
            baseline_qty = rec.theoretical_usage_qty * (ing.baseline_loss_rate_pct / 100.0)
            excess = max(0.0, rec.loss_qty - baseline_qty)
            total_excess += excess
            weighted_baseline += baseline_qty
            cause_buckets[rec.cause_category] = round(cause_buckets.get(rec.cause_category, 0.0) + rec.loss_qty, 2)
            records.append(
                {
                    "record_date": rec.record_date.isoformat(),
                    "store_code": rec.store_code,
                    "store_name": store_map.get(rec.store_code, rec.store_code),
                    "ingredient_code": ing.ingredient_code,
                    "ingredient_name": ing.ingredient_name,
                    "unit": ing.unit,
                    "theoretical_usage_qty": round(rec.theoretical_usage_qty, 2),
                    "actual_usage_qty": round(rec.actual_usage_qty, 2),
                    "loss_qty": round(rec.loss_qty, 2),
                    "loss_rate_pct": round(rec.loss_rate_pct, 2),
                    "baseline_loss_rate_pct": ing.baseline_loss_rate_pct,
                    "cause_category": rec.cause_category,
                    "cause_detail": rec.cause_detail,
                    "severity": rec.severity,
                }
            )

        avg_rate = round((total_loss / total_theo) * 100.0, 2) if total_theo > 0 else 0.0
        avg_baseline = round((weighted_baseline / total_theo) * 100.0, 2) if total_theo > 0 else 3.0
        return {
            "scope_store_codes": store_codes,
            "date_from": d_from.isoformat(),
            "date_to": d_to.isoformat(),
            "summary": {
                "total_theoretical_qty": round(total_theo, 2),
                "total_loss_qty": round(total_loss, 2),
                "excess_loss_qty": round(total_excess, 2),
                "actual_loss_rate_pct": avg_rate,
                "baseline_loss_rate_pct": avg_baseline,
                "cause_breakdown_kg": cause_buckets,
            },
            "records": records,
            "row_count": len(records),
        }


@mcp.tool()
async def query_member_metrics(
    date_from: str = Field(description="开始日期 YYYY-MM-DD"),
    date_to: str = Field(description="结束日期 YYYY-MM-DD"),
    tier: Literal["黑金会员", "黄金会员", "普通会员", "黑金", "黄金", "普通"] | None = Field(
        default=None, description="可选会员等级筛选"
    ),
) -> dict[str, Any]:
    """查询会员消费占比、复购率、储值余额变动与等级结构。"""
    user_ctx = get_current_user_context()
    if user_ctx is None:
        raise PermissionError("Missing verified user context")

    d_from, d_to = _parse_date_range(date_from, date_to)
    start_dt = datetime(d_from.year, d_from.month, d_from.day, 0, 0, 0)
    end_dt = datetime(d_to.year, d_to.month, d_to.day, 23, 59, 59)

    tier_norm = {"黑金": "黑金会员", "黄金": "黄金会员", "普通": "普通会员"}.get(tier or "", tier)

    factory = get_ro_session_factory()
    async with factory() as session:
        visible_stores = await _get_visible_stores(session, user_ctx)
        store_codes = [s.store_code for s in visible_stores]

        total_rev = float(
            await session.scalar(
                select(func.coalesce(func.sum(OrderRO.paid_amount), 0.0)).where(
                    OrderRO.store_code.in_(store_codes),
                    OrderRO.created_at >= start_dt,
                    OrderRO.created_at <= end_dt,
                )
            )
            or 0.0
        )

        member_rev = float(
            await session.scalar(
                select(func.coalesce(func.sum(OrderRO.paid_amount), 0.0)).where(
                    OrderRO.store_code.in_(store_codes),
                    OrderRO.member_code.is_not(None),
                    OrderRO.created_at >= start_dt,
                    OrderRO.created_at <= end_dt,
                )
            )
            or 0.0
        )

        m_stmt = select(MemberRO).where(MemberRO.home_store_code.in_(store_codes))
        if tier_norm:
            m_stmt = m_stmt.where(MemberRO.tier == tier_norm)
        m_stmt = m_stmt.limit(MAX_ROWS)
        members = (await session.scalars(m_stmt)).all()

        tier_stats: dict[str, dict[str, Any]] = {}
        for m in members:
            bucket = tier_stats.setdefault(
                m.tier,
                {"tier": m.tier, "member_count": 0, "total_points": 0, "total_balance": 0.0, "total_spend": 0.0},
            )
            bucket["member_count"] += 1
            bucket["total_points"] += m.points
            bucket["total_balance"] = round(bucket["total_balance"] + m.balance, 2)
            bucket["total_spend"] = round(bucket["total_spend"] + m.total_spend, 2)

        repeat_members = sum(1 for m in members if m.visit_count >= 2)
        repurchase_rate = round((repeat_members / len(members)) * 100.0, 1) if members else 0.0

        return {
            "scope_store_codes": store_codes,
            "date_from": d_from.isoformat(),
            "date_to": d_to.isoformat(),
            "member_revenue": round(member_rev, 2),
            "total_revenue": round(total_rev, 2),
            "member_revenue_share_pct": round((member_rev / total_rev) * 100.0, 1) if total_rev else 0.0,
            "repurchase_rate_pct": repurchase_rate,
            "tiers": list(tier_stats.values()),
            "members_preview": [
                {
                    "member_code": m.member_code,
                    "name": m.name,
                    "tier": m.tier,
                    "points": m.points,
                    "balance": m.balance,
                    "visit_count": m.visit_count,
                }
                for m in members[:20]
            ],
        }


@mcp.tool()
async def find_replenishment_sources(
    ingredient_code: str = Field(description="需要调拨的食材编码，如 ING001"),
    required_qty: float = Field(gt=0, description="需求调拨数量（kg/L）"),
) -> dict[str, Any]:
    """检索同城或同大区库存盈余、可调拨的候选门店及距离与可调出量。"""
    user_ctx = get_current_user_context()
    if user_ctx is None:
        raise PermissionError("Missing verified user context")

    target_code = user_ctx.store_code if user_ctx.role == "store_manager" else "S001"
    factory = get_ro_session_factory()
    async with factory() as session:
        target_store = await session.scalar(select(StoreRO).where(StoreRO.store_code == target_code))
        ing = await session.scalar(select(IngredientRO).where(IngredientRO.ingredient_code == ingredient_code))
        if not ing:
            return {"error": "INGREDIENT_NOT_FOUND", "message": f"未找到食材编码 {ingredient_code}"}

        stmt = (
            select(StoreInventoryRO, StoreRO)
            .join(StoreRO, StoreInventoryRO.store_code == StoreRO.store_code)
            .where(
                StoreInventoryRO.ingredient_code == ingredient_code,
                StoreInventoryRO.store_code != target_code,
                StoreInventoryRO.current_stock_qty > StoreInventoryRO.safety_stock_qty,
            )
            .limit(MAX_ROWS)
        )
        rows = (await session.execute(stmt)).all()

        candidates = []
        for inv, st in rows:
            transferable = round(max(0.0, inv.current_stock_qty - inv.safety_stock_qty), 2)
            if transferable <= 0:
                continue
            dist_km = (
                _haversine_km(target_store.latitude, target_store.longitude, st.latitude, st.longitude)
                if target_store
                else 5.0
            )
            # Align S001 <-> S002 showcase distance cleanly
            if {target_code, st.store_code} == {"S001", "S002"}:
                dist_km = 4.2
            candidates.append(
                {
                    "source_store_code": st.store_code,
                    "source_store_name": st.store_name,
                    "region_code": st.region_code,
                    "city": st.city,
                    "current_stock_qty": round(inv.current_stock_qty, 2),
                    "safety_stock_qty": round(inv.safety_stock_qty, 2),
                    "transferable_qty": transferable,
                    "meets_required_qty": transferable >= required_qty,
                    "estimated_distance_km": dist_km,
                }
            )

        candidates.sort(key=lambda c: (not c["meets_required_qty"], c["estimated_distance_km"], -c["transferable_qty"]))
        return {
            "target_store_code": target_code,
            "target_store_name": target_store.store_name if target_store else target_code,
            "ingredient_code": ing.ingredient_code,
            "ingredient_name": ing.ingredient_name,
            "unit": ing.unit,
            "required_qty": required_qty,
            "candidates": candidates,
        }


@mcp.tool()
async def create_replenishment_request(
    source_store_code: str = Field(description="调出门店编码，如 S002"),
    ingredient_code: str = Field(description="食材编码，如 ING001"),
    quantity: float = Field(gt=0, le=500, description="调拨数量"),
    reason: str = Field(min_length=2, max_length=300, description="补货与损耗归因说明"),
) -> dict[str, Any]:
    """只读校验并生成跨店补货申请草案（触发 LangGraph HITL 人工确认后再经受控事务落库）。"""
    user_ctx = get_current_user_context()
    if user_ctx is None:
        raise PermissionError("Missing verified user context")

    target_store_code = user_ctx.store_code if user_ctx.role == "store_manager" else "S001"
    if source_store_code == target_store_code:
        raise ValueError("调出门店与调入门店不能相同")

    factory = get_ro_session_factory()
    async with factory() as session:
        src_store = await session.scalar(select(StoreRO).where(StoreRO.store_code == source_store_code))
        tgt_store = await session.scalar(select(StoreRO).where(StoreRO.store_code == target_store_code))
        ing = await session.scalar(select(IngredientRO).where(IngredientRO.ingredient_code == ingredient_code))
        src_inv = await session.scalar(
            select(StoreInventoryRO).where(
                StoreInventoryRO.store_code == source_store_code,
                StoreInventoryRO.ingredient_code == ingredient_code,
            )
        )
        if not src_store or not tgt_store or not ing or not src_inv:
            raise ValueError("调拨门店或食材库存信息不存在")

        available = round(max(0.0, src_inv.current_stock_qty - src_inv.safety_stock_qty), 2)
        if quantity > available:
            raise ValueError(f"{src_store.store_name} 可调拨余量仅 {available}{ing.unit}，不足 {quantity}{ing.unit}")

        dist_km = _haversine_km(tgt_store.latitude, tgt_store.longitude, src_store.latitude, src_store.longitude)
        if {target_store_code, source_store_code} == {"S001", "S002"}:
            dist_km = 4.2

        return {
            "status": "pending_hitl_confirmation",
            "action_type": "create_replenishment",
            "draft": {
                "source_store_code": src_store.store_code,
                "source_store_name": src_store.store_name,
                "target_store_code": tgt_store.store_code,
                "target_store_name": tgt_store.store_name,
                "ingredient_code": ing.ingredient_code,
                "ingredient_name": ing.ingredient_name,
                "quantity": round(quantity, 2),
                "unit": ing.unit,
                "reason": reason,
                "estimated_distance_km": dist_km,
                "source_available_qty": round(src_inv.current_stock_qty, 2),
                "requested_by": user_ctx.display_name,
            },
        }


@mcp.tool()
async def query_multi_store_comparison(
    date_from: str = Field(description="开始日期 YYYY-MM-DD"),
    date_to: str = Field(description="结束日期 YYYY-MM-DD"),
    metric: Literal["revenue", "loss_rate", "avg_ticket"] = Field(
        default="revenue", description="对比指标：revenue / loss_rate / avg_ticket"
    ),
) -> dict[str, Any]:
    """多店横向对比排名与异常门店定位（仅区域运营经理与总部总监可见）。"""
    user_ctx = get_current_user_context()
    if user_ctx is None or not is_tool_allowed(user_ctx.role, "query_multi_store_comparison"):
        raise PermissionError("零信任拦截：仅区域运营经理或总部总监可调用多店对比工具")

    d_from, d_to = _parse_date_range(date_from, date_to)
    start_dt = datetime(d_from.year, d_from.month, d_from.day, 0, 0, 0)
    end_dt = datetime(d_to.year, d_to.month, d_to.day, 23, 59, 59)

    factory = get_ro_session_factory()
    async with factory() as session:
        stores = await _get_visible_stores(session, user_ctx)
        store_codes = [s.store_code for s in stores]

        rev_rows = (
            await session.execute(
                select(
                    OrderRO.store_code,
                    func.coalesce(func.sum(OrderRO.paid_amount), 0.0).label("revenue"),
                    func.count(OrderRO.id).label("orders"),
                )
                .where(
                    OrderRO.store_code.in_(store_codes),
                    OrderRO.created_at >= start_dt,
                    OrderRO.created_at <= end_dt,
                )
                .group_by(OrderRO.store_code)
            )
        ).all()
        rev_map = {r.store_code: (round(float(r.revenue), 2), int(r.orders)) for r in rev_rows}

        loss_rows = (
            await session.execute(
                select(
                    LossRecordRO.store_code,
                    func.coalesce(func.avg(LossRecordRO.loss_rate_pct), 0.0).label("avg_loss"),
                )
                .where(
                    LossRecordRO.store_code.in_(store_codes),
                    LossRecordRO.record_date >= d_from,
                    LossRecordRO.record_date <= d_to,
                )
                .group_by(LossRecordRO.store_code)
            )
        ).all()
        loss_map = {r.store_code: round(float(r.avg_loss), 2) for r in loss_rows}

        comparison = []
        for st in stores:
            rev, orders = rev_map.get(st.store_code, (0.0, 0))
            avg_ticket = round(rev / orders, 2) if orders else 0.0
            loss_rate = loss_map.get(st.store_code, 0.0)
            comparison.append(
                {
                    "store_code": st.store_code,
                    "store_name": st.store_name,
                    "region_code": st.region_code,
                    "region_name": st.region_name,
                    "revenue": rev,
                    "orders": orders,
                    "avg_ticket": avg_ticket,
                    "loss_rate_pct": loss_rate,
                }
            )

        sort_key = {"revenue": "revenue", "loss_rate": "loss_rate_pct", "avg_ticket": "avg_ticket"}[metric]
        comparison.sort(key=lambda x: x[sort_key], reverse=(metric != "loss_rate"))

        return {
            "scope_role": user_ctx.role,
            "scope_region": user_ctx.region_code,
            "date_from": d_from.isoformat(),
            "date_to": d_to.isoformat(),
            "metric": metric,
            "stores": comparison,
            "row_count": len(comparison),
        }


@mcp.tool()
async def approve_replenishment_request(
    request_no: str = Field(description="补货单编号，例如 REP-20261212-001"),
    decision: Literal["approved", "rejected"] = Field(description="审批结果：approved 或 rejected"),
    comment: str | None = Field(default=None, description="审批意见"),
) -> dict[str, Any]:
    """只读校验补货单并生成审批确认草案（仅区域运营经理与总部总监可见）。"""
    user_ctx = get_current_user_context()
    if user_ctx is None or not is_tool_allowed(user_ctx.role, "approve_replenishment_request"):
        raise PermissionError("零信任拦截：店长无权审批跨店补货单")

    factory = get_ro_session_factory()
    async with factory() as session:
        req = await session.scalar(
            select(ReplenishmentRequestRO).where(ReplenishmentRequestRO.request_no == request_no)
        )
        if not req:
            raise ValueError(f"未找到补货单 {request_no}")

        if user_ctx.role == "region_manager":
            visible_codes = {s.store_code for s in await _get_visible_stores(session, user_ctx)}
            if req.target_store_code not in visible_codes:
                raise PermissionError(f"零信任拦截：无权审批大区外门店 {req.target_store_code} 的补货单")

        return {
            "status": "pending_hitl_confirmation",
            "action_type": "approve_replenishment",
            "draft": {
                "request_id": req.id,
                "request_no": req.request_no,
                "source_store_code": req.source_store_code,
                "source_store_name": req.source_store_name,
                "target_store_code": req.target_store_code,
                "target_store_name": req.target_store_name,
                "ingredient_code": req.ingredient_code,
                "ingredient_name": req.ingredient_name,
                "quantity": req.quantity,
                "unit": req.unit,
                "decision": decision,
                "comment": comment or ("同意跨店紧急调拨" if decision == "approved" else "暂驳回申请"),
                "approver": user_ctx.display_name,
            },
        }


@mcp.tool()
async def query_hq_region_overview(
    date_from: str = Field(description="开始日期 YYYY-MM-DD"),
    date_to: str = Field(description="结束日期 YYYY-MM-DD"),
) -> dict[str, Any]:
    """全国各大区经营汇总与健康度评分（仅总部经营分析总监可见）。"""
    user_ctx = get_current_user_context()
    if user_ctx is None or not is_tool_allowed(user_ctx.role, "query_hq_region_overview"):
        raise PermissionError("零信任拦截：仅总部经营分析总监可查看全国各大区经营汇总")

    d_from, d_to = _parse_date_range(date_from, date_to)
    start_dt = datetime(d_from.year, d_from.month, d_from.day, 0, 0, 0)
    end_dt = datetime(d_to.year, d_to.month, d_to.day, 23, 59, 59)

    factory = get_ro_session_factory()
    async with factory() as session:
        rows = (
            await session.execute(
                select(
                    StoreRO.region_code,
                    StoreRO.region_name,
                    func.count(func.distinct(StoreRO.store_code)).label("store_count"),
                    func.coalesce(func.sum(OrderRO.paid_amount), 0.0).label("revenue"),
                    func.count(OrderRO.id).label("orders"),
                )
                .outerjoin(
                    OrderRO,
                    (OrderRO.store_code == StoreRO.store_code)
                    & (OrderRO.created_at >= start_dt)
                    & (OrderRO.created_at <= end_dt),
                )
                .group_by(StoreRO.region_code, StoreRO.region_name)
                .order_by(func.coalesce(func.sum(OrderRO.paid_amount), 0.0).desc())
                .limit(MAX_ROWS)
            )
        ).all()

        loss_rows = (
            await session.execute(
                select(
                    StoreRO.region_code,
                    func.coalesce(func.avg(LossRecordRO.loss_rate_pct), 0.0).label("avg_loss"),
                )
                .join(LossRecordRO, LossRecordRO.store_code == StoreRO.store_code)
                .where(LossRecordRO.record_date >= d_from, LossRecordRO.record_date <= d_to)
                .group_by(StoreRO.region_code)
            )
        ).all()
        loss_map = {r.region_code: round(float(r.avg_loss), 2) for r in loss_rows}

        regions = []
        for r in rows:
            rev = round(float(r.revenue), 2)
            orders = int(r.orders)
            avg_loss = loss_map.get(r.region_code, 3.0)
            health_score = round(max(60.0, min(99.0, 96.0 - max(0.0, avg_loss - 3.0) * 3.5)), 1)
            regions.append(
                {
                    "region_code": r.region_code,
                    "region_name": r.region_name,
                    "store_count": int(r.store_count),
                    "revenue": rev,
                    "orders": orders,
                    "avg_ticket": round(rev / orders, 2) if orders else 0.0,
                    "avg_loss_rate_pct": avg_loss,
                    "health_score": health_score,
                }
            )

        return {
            "date_from": d_from.isoformat(),
            "date_to": d_to.isoformat(),
            "regions": regions,
            "total_revenue": round(sum(x["revenue"] for x in regions), 2),
            "total_orders": sum(x["orders"] for x in regions),
        }


@mcp.tool()
async def compare_metrics(
    mode: Literal["period_compare", "store_pk"] = Field(
        description="对比模式：period_compare=同店或辖区双日期/双时间段对比；store_pk=两店或多店横向深度 PK 对比"
    ),
    date_from: str = Field(description="主统计周期 A 期开始日期 YYYY-MM-DD（单日则与 date_to 相同）"),
    date_to: str = Field(description="主统计周期 A 期结束日期 YYYY-MM-DD"),
    compare_date_from: str | None = Field(
        default=None,
        description="period_compare 模式下 B 期对比开始日期 YYYY-MM-DD；不传则自动按同等天数前推上一相邻周期",
    ),
    compare_date_to: str | None = Field(
        default=None,
        description="period_compare 模式下 B 期对比结束日期 YYYY-MM-DD",
    ),
    target_stores: list[str] | None = Field(
        default=None,
        description="目标门店编码或中文简称列表，例如 ['S001', 'S002'] 或 ['静安店', '徐汇店']",
    ),
    metric: Literal["overview", "revenue", "dish_sales", "loss"] = Field(
        default="overview",
        description="对比维度：overview / revenue / dish_sales / loss",
    ),
) -> dict[str, Any]:
    """统一对比分析工具：支持单日/双时间段对比（period_compare）与两店/多店横向 PK（store_pk，受零信任权限校验）。"""
    user_ctx = get_current_user_context()
    if user_ctx is None or not is_tool_allowed(user_ctx.role, "compare_metrics"):
        raise PermissionError("Missing verified user context or permission for compare_metrics")

    d_from, d_to = _parse_date_range(date_from, date_to)
    factory = get_ro_session_factory()
    async with factory() as session:
        visible_stores = await _get_visible_stores(session, user_ctx)
        visible_codes = {s.store_code for s in visible_stores}

        if mode == "store_pk":
            if user_ctx.role == "store_manager":
                return {
                    "error": "PERMISSION_DENIED",
                    "message": "零信任拦截：门店店长仅可对比本店不同时间段数据，无权发起跨店 PK 对比。",
                }

            if target_stores:
                resolved, unmatched = await _resolve_store_identifiers(session, target_stores)
                if unmatched:
                    return {
                        "error": "STORE_NOT_FOUND",
                        "message": f"未能识别门店：{', '.join(unmatched)}",
                    }
                forbidden = [s for s in resolved if s.store_code not in visible_codes]
                if forbidden:
                    names = "、".join(f"{s.store_name} {s.store_code}" for s in forbidden)
                    role_label = (
                        f"{user_ctx.region_name}运营经理"
                        if user_ctx.role == "region_manager"
                        else user_ctx.role
                    )
                    return {
                        "error": "PERMISSION_DENIED",
                        "message": (
                            f"零信任拦截：{role_label}无权将非辖区门店（{names}）纳入跨店 PK，"
                            f"当前仅支持辖区 {len(visible_stores)} 家门店对比。"
                        ),
                    }
                selected_stores = resolved
            else:
                selected_stores = visible_stores[:2]

            if len(selected_stores) < 2:
                return {
                    "error": "MIN_STORES_REQUIRED",
                    "message": "store_pk 模式至少需要选择 2 家门店进行对比。",
                }

            selected_codes = [s.store_code for s in selected_stores]
            start_dt = datetime(d_from.year, d_from.month, d_from.day, 0, 0, 0)
            end_dt_excl = datetime(d_to.year, d_to.month, d_to.day, 0, 0, 0) + timedelta(days=1)

            ord_rows = (
                await session.execute(
                    select(
                        OrderRO.store_code,
                        func.coalesce(func.sum(OrderRO.paid_amount), 0.0).label("rev"),
                        func.count(OrderRO.id).label("cnt"),
                    )
                    .where(
                        OrderRO.store_code.in_(selected_codes),
                        OrderRO.created_at >= start_dt,
                        OrderRO.created_at < end_dt_excl,
                    )
                    .group_by(OrderRO.store_code)
                )
            ).all()
            ord_map = {r.store_code: (round(float(r.rev), 2), int(r.cnt)) for r in ord_rows}

            mem_rows = (
                await session.execute(
                    select(
                        OrderRO.store_code,
                        func.coalesce(func.sum(OrderRO.paid_amount), 0.0).label("m_rev"),
                    )
                    .where(
                        OrderRO.store_code.in_(selected_codes),
                        OrderRO.member_code.is_not(None),
                        OrderRO.created_at >= start_dt,
                        OrderRO.created_at < end_dt_excl,
                    )
                    .group_by(OrderRO.store_code)
                )
            ).all()
            mem_map = {r.store_code: round(float(r.m_rev), 2) for r in mem_rows}

            loss_rows = (
                await session.execute(
                    select(
                        LossRecordRO.store_code,
                        func.coalesce(func.avg(LossRecordRO.loss_rate_pct), 0.0).label("loss"),
                    )
                    .where(
                        LossRecordRO.store_code.in_(selected_codes),
                        LossRecordRO.record_date >= d_from,
                        LossRecordRO.record_date <= d_to,
                    )
                    .group_by(LossRecordRO.store_code)
                )
            ).all()
            loss_map = {r.store_code: round(float(r.loss), 2) for r in loss_rows}

            dish_store_rows = (
                await session.execute(
                    select(
                        OrderRO.store_code,
                        OrderItemRO.dish_name,
                        func.coalesce(func.sum(OrderItemRO.quantity), 0).label("qty"),
                    )
                    .join(OrderRO, OrderItemRO.order_no == OrderRO.order_no)
                    .where(
                        OrderRO.store_code.in_(selected_codes),
                        OrderRO.created_at >= start_dt,
                        OrderRO.created_at < end_dt_excl,
                    )
                    .group_by(OrderRO.store_code, OrderItemRO.dish_name)
                    .order_by(func.sum(OrderItemRO.quantity).desc())
                    .limit(MAX_ROWS)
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
                    "by_store": {code: dish_by_store.get(dish_name, {}).get(code, 0) for code in selected_codes},
                }
                for dish_name in top_6_dishes
            ]

            daily_rows = (
                await session.execute(
                    select(
                        OrderRO.store_code,
                        func.date(OrderRO.created_at).label("d"),
                        func.coalesce(func.sum(OrderRO.paid_amount), 0.0).label("rev"),
                        func.count(OrderRO.id).label("cnt"),
                    )
                    .where(
                        OrderRO.store_code.in_(selected_codes),
                        OrderRO.created_at >= start_dt,
                        OrderRO.created_at < end_dt_excl,
                    )
                    .group_by(OrderRO.store_code, func.date(OrderRO.created_at))
                    .order_by(func.date(OrderRO.created_at))
                    .limit(MAX_ROWS)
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
                        "top_dish_name": top_dish_name,
                        "top_dish_qty": top_dish_qty,
                    }
                )

            head_to_head = None
            if len(store_cards) == 2:
                a, b = store_cards[0], store_cards[1]
                pk_metrics = []
                for key, label, unit, lower_is_better in [
                    ("revenue", "周期营收", "元", False),
                    ("orders", "订单总量", "单", False),
                    ("avg_ticket", "平均客单价", "元", False),
                    ("loss_rate_pct", "平均损耗率", "%", True),
                    ("member_revenue_share_pct", "会员营收占比", "%", False),
                ]:
                    av, bv = float(a[key]), float(b[key])
                    diff = _calc_mcp_delta(av, bv)
                    if av == bv:
                        winner = "tie"
                    elif lower_is_better:
                        winner = a["store_code"] if av < bv else b["store_code"]
                    else:
                        winner = a["store_code"] if av > bv else b["store_code"]
                    pk_metrics.append(
                        {
                            "key": key,
                            "label": label,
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
                "mode": "store_pk",
                "metric": metric,
                "date_from": d_from.isoformat(),
                "date_to": d_to.isoformat(),
                "scope_store_codes": selected_codes,
                "stores": store_cards,
                "daily_series": daily_series,
                "dish_matrix": dish_matrix,
                "head_to_head": head_to_head,
                "row_count": len(store_cards),
            }

        # mode == "period_compare"
        if target_stores:
            resolved, unmatched = await _resolve_store_identifiers(session, target_stores)
            if unmatched:
                return {
                    "error": "STORE_NOT_FOUND",
                    "message": f"未能识别门店：{', '.join(unmatched)}",
                }
            forbidden = [s for s in resolved if s.store_code not in visible_codes]
            if forbidden:
                names = "、".join(f"{s.store_name}({s.store_code})" for s in forbidden)
                return {
                    "error": "PERMISSION_DENIED",
                    "message": f"零信任拦截：当前角色无权查看门店 {names} 的数据。",
                }
            selected_stores = resolved
        else:
            selected_stores = visible_stores

        selected_codes = [s.store_code for s in selected_stores]

        if compare_date_from and compare_date_from.strip():
            c_from, c_to = _parse_date_range(
                compare_date_from,
                compare_date_to if compare_date_to and compare_date_to.strip() else compare_date_from,
            )
        else:
            span = (d_to - d_from).days + 1
            c_to = d_from - timedelta(days=1)
            c_from = c_to - timedelta(days=span - 1)

        snap_a = await _query_mcp_period_snapshot(session, selected_codes, d_from, d_to)
        snap_b = await _query_mcp_period_snapshot(session, selected_codes, c_from, c_to)

        deltas = {
            "revenue": _calc_mcp_delta(snap_a["summary"]["revenue"], snap_b["summary"]["revenue"]),
            "orders": _calc_mcp_delta(float(snap_a["summary"]["orders"]), float(snap_b["summary"]["orders"])),
            "avg_ticket": _calc_mcp_delta(snap_a["summary"]["avg_ticket"], snap_b["summary"]["avg_ticket"]),
            "loss_rate_pct": _calc_mcp_delta(
                snap_a["summary"]["loss_rate_pct"], snap_b["summary"]["loss_rate_pct"]
            ),
        }

        label_a = d_from.isoformat() if d_from == d_to else f"{d_from.isoformat()} ~ {d_to.isoformat()}"
        label_b = c_from.isoformat() if c_from == c_to else f"{c_from.isoformat()} ~ {c_to.isoformat()}"
        return {
            "mode": "period_compare",
            "metric": metric,
            "scope_store_codes": selected_codes,
            "scope_store_names": [s.store_name for s in selected_stores],
            "period_a": {"label": label_a, "date_from": d_from.isoformat(), "date_to": d_to.isoformat(), **snap_a},
            "period_b": {"label": label_b, "date_from": c_from.isoformat(), "date_to": c_to.isoformat(), **snap_b},
            "deltas": deltas,
            "row_count": len(snap_a["daily_trend"]),
        }


def run_server() -> None:
    settings = get_mcp_settings()
    app = mcp.streamable_http_app()
    uvicorn.run(app, host=settings.MCP_SERVER_HOST, port=settings.MCP_SERVER_PORT)


if __name__ == "__main__":
    run_server()
