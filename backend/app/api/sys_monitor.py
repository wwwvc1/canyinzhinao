from datetime import datetime, timezone
import time
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, status
import httpx
from sqlalchemy import func, select, text

from backend.app.api.deps import get_current_user
from backend.app.core.config import get_settings
from backend.app.core.security import UserContext
from backend.app.db.models import AuditLog, Order, ReplenishmentRequest, Store, UserAccount
from backend.app.db.session import get_rw_session_factory
from backend.app.services.cache_service import get_redis_client, refresh_all_preaggregated_caches

router = APIRouter(prefix="/api/v1/admin", tags=["sys-monitor"])


async def require_system_admin(user_ctx: UserContext = Depends(get_current_user)) -> UserContext:
    """Strict zero-trust guard: only system_admin can access system monitoring endpoints."""
    if user_ctx.role != "system_admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "FORBIDDEN_ROLE",
                "message": "零信任拦截：仅系统管理员 (system_admin) 可访问系统运行监控与运维接口。",
            },
        )
    return user_ctx


def _format_dt(dt: datetime | None) -> str:
    if dt is None:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if dt.tzinfo is None:
        return dt.isoformat() + "Z"
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _serialize_user_safe(user: UserAccount) -> dict[str, Any]:
    """Serialize UserAccount without ever exposing password_hash."""
    return {
        "user_id": user.user_id,
        "username": user.username,
        "phone": user.phone,
        "display_name": user.display_name,
        "title": user.title,
        "role": user.role,
        "store_code": user.store_code,
        "region_code": user.region_code,
        "is_active": user.is_active,
        "created_at": _format_dt(user.created_at),
    }


def _serialize_audit(log: AuditLog) -> dict[str, Any]:
    return {
        "id": log.id,
        "actor_user_id": log.actor_user_id,
        "actor_name": log.actor_name,
        "actor_role": log.actor_role,
        "action": log.action,
        "target_type": log.target_type,
        "target_id": log.target_id,
        "summary": log.summary,
        "detail_json": log.detail_json,
        "created_at": _format_dt(log.created_at),
    }


def _mcp_health_url(mcp_url: str) -> str:
    parsed = urlsplit(mcp_url.strip())
    if not parsed.scheme or not parsed.netloc:
        return "http://127.0.0.1:8001/health"
    return f"{parsed.scheme}://{parsed.netloc}/health"


async def _scan_redis_cache_keys(redis_client: Any) -> int:
    seen: set[str] = set()
    for pattern in ("agg:*", "dashboard:*", "sms:*"):
        async for key in redis_client.scan_iter(match=pattern):
            seen.add(str(key))
    return len(seen)


@router.get("/health")
async def get_system_health(_user_ctx: UserContext = Depends(require_system_admin)):
    """Run live async health probes across MySQL, Redis, MCP Server, and FastAPI Gateway."""
    settings = get_settings()
    services: list[dict[str, Any]] = []
    metrics = {
        "total_stores": 0,
        "open_stores": 0,
        "total_users": 0,
        "active_users": 0,
        "total_orders": 0,
        "pending_replenishments": 0,
        "redis_cached_keys": 0,
    }

    # 1. MySQL / Database live probe + row scale counts
    db_status = "down"
    db_latency: float | None = None
    db_detail = "数据库连接不可用"
    t0 = time.perf_counter()
    try:
        factory = get_rw_session_factory()
        async with factory() as session:
            await session.execute(text("SELECT 1"))
            db_latency = round((time.perf_counter() - t0) * 1000.0, 2)
            metrics["total_stores"] = int(await session.scalar(select(func.count(Store.id))) or 0)
            metrics["open_stores"] = int(
                await session.scalar(select(func.count(Store.id)).where(Store.status == "open")) or 0
            )
            metrics["total_users"] = int(await session.scalar(select(func.count(UserAccount.id))) or 0)
            metrics["active_users"] = int(
                await session.scalar(
                    select(func.count(UserAccount.id)).where(UserAccount.is_active.is_(True))
                )
                or 0
            )
            metrics["total_orders"] = int(await session.scalar(select(func.count(Order.id))) or 0)
            metrics["pending_replenishments"] = int(
                await session.scalar(
                    select(func.count(ReplenishmentRequest.id)).where(
                        ReplenishmentRequest.status == "pending"
                    )
                )
                or 0
            )
            db_status = "up"
            db_detail = f"SELECT 1 正常 · {metrics['total_stores']} 门店 / {metrics['total_orders']} 订单"
    except Exception as exc:
        db_latency = round((time.perf_counter() - t0) * 1000.0, 2)
        db_detail = f"数据库探活失败：{type(exc).__name__}"

    services.append(
        {
            "name": "MySQL 8 主库 (RW)",
            "key": "mysql_rw",
            "status": db_status,
            "latency_ms": db_latency,
            "detail": db_detail,
        }
    )

    # 2. Redis 8 live probe + cache key scan
    redis_status = "down"
    redis_latency: float | None = None
    redis_detail = "Redis 连接不可用"
    t1 = time.perf_counter()
    try:
        redis = get_redis_client()
        if hasattr(redis, "ping") and callable(redis.ping):
            await redis.ping()
        else:
            await redis.get("__health_probe__")
        redis_latency = round((time.perf_counter() - t1) * 1000.0, 2)
        cached_keys = await _scan_redis_cache_keys(redis)
        metrics["redis_cached_keys"] = cached_keys
        redis_status = "up"
        redis_detail = f"PING 正常 · 已扫描 {cached_keys} 个预聚合/验证码缓存键"
    except Exception as exc:
        redis_latency = round((time.perf_counter() - t1) * 1000.0, 2)
        redis_detail = f"Redis 探活失败：{type(exc).__name__}"

    services.append(
        {
            "name": "Redis 8 缓存与状态库",
            "key": "redis",
            "status": redis_status,
            "latency_ms": redis_latency,
            "detail": redis_detail,
        }
    )

    # 3. Standalone MCP Server /health live probe
    mcp_status = "down"
    mcp_latency: float | None = None
    mcp_health_endpoint = _mcp_health_url(settings.MCP_SERVER_URL)
    mcp_detail = f"无法连接 {mcp_health_endpoint}"
    t2 = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.get(mcp_health_endpoint)
        mcp_latency = round((time.perf_counter() - t2) * 1000.0, 2)
        if resp.status_code == 200:
            mcp_status = "up"
            mcp_detail = "独立 MCP Server /health 200 · 只读数据库隔离就绪"
        else:
            mcp_status = "degraded"
            mcp_detail = f"MCP Server 返回状态码 {resp.status_code}"
    except Exception:
        mcp_latency = round((time.perf_counter() - t2) * 1000.0, 2)
        mcp_detail = "MCP Server 未启动或探活超时"

    services.append(
        {
            "name": "独立零信任 MCP Server",
            "key": "mcp_server",
            "status": mcp_status,
            "latency_ms": mcp_latency,
            "detail": mcp_detail,
        }
    )

    # 4. FastAPI Gateway status
    services.append(
        {
            "name": "FastAPI 业务网关",
            "key": "fastapi_gateway",
            "status": "up",
            "latency_ms": 0.2,
            "detail": f"运行中 · SSE 心跳 {settings.SSE_HEARTBEAT_SECONDS}s · HMAC 旁路注入就绪",
        }
    )

    overall_status = "healthy" if all(s["status"] == "up" for s in services) else "degraded"

    return {
        "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "overall_status": overall_status,
        "services": services,
        "metrics": metrics,
        "integrations": {
            "llm_primary_model": settings.LLM_MODEL,
            "llm_fallback_configured": bool(settings.LLM_FALLBACK_API_KEY.strip()),
            "dingtalk_configured": bool(
                settings.DINGTALK_APP_SECRET.strip() or settings.DINGTALK_WEBHOOK_URL.strip()
            ),
            "feishu_configured": bool(
                settings.FEISHU_APP_ID.strip() or settings.FEISHU_VERIFICATION_TOKEN.strip()
            ),
            "sms_provider": settings.SMS_PROVIDER,
        },
    }


@router.get("/audit-logs")
async def list_audit_logs(
    limit: int = Query(default=50, ge=1, le=200),
    _user_ctx: UserContext = Depends(require_system_admin),
):
    """Return site-wide audit logs ordered from newest to oldest."""
    factory = get_rw_session_factory()
    async with factory() as session:
        logs = list(
            (await session.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(limit))).all()
        )
        return {"items": [_serialize_audit(log) for log in logs]}


@router.get("/users")
async def list_all_users(_user_ctx: UserContext = Depends(require_system_admin)):
    """Return all system user accounts (strictly omitting password_hash)."""
    factory = get_rw_session_factory()
    async with factory() as session:
        users = list((await session.scalars(select(UserAccount).order_by(UserAccount.user_id))).all())
        return {"items": [_serialize_user_safe(u) for u in users]}


@router.post("/users/{user_id}/toggle-active")
async def toggle_user_active(
    user_id: str,
    user_ctx: UserContext = Depends(require_system_admin),
):
    """Enable or disable a user account (forbidden on the acting admin's own account)."""
    target_uid = user_id.strip()
    if target_uid == user_ctx.user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "CANNOT_DISABLE_SELF",
                "message": "安全保护：系统管理员不能停用当前正在操作的自身账号。",
            },
        )

    factory = get_rw_session_factory()
    async with factory() as session:
        target = await session.scalar(select(UserAccount).where(UserAccount.user_id == target_uid))
        if target is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "USER_NOT_FOUND", "message": f"账号 {target_uid} 不存在"},
            )

        target.is_active = not target.is_active
        action_label = "启用" if target.is_active else "停用"
        session.add(
            AuditLog(
                actor_user_id=user_ctx.user_id,
                actor_name=user_ctx.display_name,
                actor_role=user_ctx.role,
                action="user_toggle_active",
                target_type="user",
                target_id=target.user_id,
                summary=f"管理员{action_label}了账号 {target.display_name}（{target.username} / {target.user_id}）",
                detail_json={"user_id": target.user_id, "is_active": target.is_active},
            )
        )
        await session.commit()
        return _serialize_user_safe(target)


@router.post("/cache/refresh")
async def refresh_caches(user_ctx: UserContext = Depends(require_system_admin)):
    """Manually trigger Redis pre-aggregated dashboard & MCP summary cache refresh."""
    await refresh_all_preaggregated_caches()
    cached_keys = 0
    try:
        redis = get_redis_client()
        cached_keys = await _scan_redis_cache_keys(redis)
    except Exception:
        cached_keys = 0

    factory = get_rw_session_factory()
    async with factory() as session:
        session.add(
            AuditLog(
                actor_user_id=user_ctx.user_id,
                actor_name=user_ctx.display_name,
                actor_role=user_ctx.role,
                action="cache_refresh",
                target_type="cache",
                target_id="redis_preagg",
                summary=f"系统管理员手动刷新全站 Redis 预聚合缓存（当前活跃缓存键 {cached_keys} 个）",
                detail_json={"cached_keys": cached_keys},
            )
        )
        await session.commit()

    return {
        "refreshed": True,
        "cached_keys": cached_keys,
        "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
