import base64
from contextvars import ContextVar
import hashlib
import hmac
import json
import time
from typing import Literal

from pydantic import BaseModel

from mcp_server.config import get_mcp_settings

RoleType = Literal["store_manager", "region_manager", "hq_director", "system_admin"]


class MCPUserContext(BaseModel):
    """Verified user identity injected via HMAC-signed HTTP headers."""

    user_id: str
    username: str
    display_name: str
    title: str
    role: RoleType
    store_code: str
    store_name: str
    region_code: str
    region_name: str
    ts: int | None = None


_current_user_ctx: ContextVar[MCPUserContext | None] = ContextVar("mcp_current_user_ctx", default=None)

TOOL_META: dict[str, dict[str, str]] = {
    "query_store_revenue": {
        "description": "查询营收、订单量、客单价、同比环比趋势",
        "category": "analytics",
    },
    "query_dish_sales_ranking": {
        "description": "查询菜品销量与销售额排行榜",
        "category": "analytics",
    },
    "query_inventory_status": {
        "description": "查询库存现存量、安全水位与临期预警",
        "category": "inventory",
    },
    "analyze_loss_attribution": {
        "description": "异常损耗多维归因（BOM理论耗用 vs 实际损耗）",
        "category": "loss_control",
    },
    "query_member_metrics": {
        "description": "查询会员消费占比、复购率与储值积分活跃度",
        "category": "member",
    },
    "find_replenishment_sources": {
        "description": "检索同城/同大区库存盈余可调拨门店",
        "category": "supply_chain",
    },
    "create_replenishment_request": {
        "description": "生成跨店补货申请草案（触发人工确认闭环）",
        "category": "supply_chain",
    },
    "query_multi_store_comparison": {
        "description": "多店横向对比排名与异常门店定位",
        "category": "management",
    },
    "approve_replenishment_request": {
        "description": "审批或驳回跨店补货申请单",
        "category": "management",
    },
    "query_hq_region_overview": {
        "description": "全国各大区经营汇总与健康度评分",
        "category": "hq_strategy",
    },
    "compare_metrics": {
        "description": "统一对比分析工具：支持单日/双时间段对比（period_compare）与两店/多店深度 PK（store_pk，多店 PK 仅限区域经理/总部总监）",
        "category": "analytics",
    },
}

ROLE_ALLOWED_TOOLS: dict[RoleType, set[str]] = {
    "store_manager": {
        "query_store_revenue",
        "query_dish_sales_ranking",
        "query_inventory_status",
        "analyze_loss_attribution",
        "query_member_metrics",
        "find_replenishment_sources",
        "create_replenishment_request",
        "compare_metrics",
    },
    "region_manager": {
        "query_store_revenue",
        "query_dish_sales_ranking",
        "query_inventory_status",
        "analyze_loss_attribution",
        "query_member_metrics",
        "find_replenishment_sources",
        "create_replenishment_request",
        "query_multi_store_comparison",
        "approve_replenishment_request",
        "compare_metrics",
    },
    "hq_director": set(TOOL_META.keys()),
    "system_admin": set(),
}

BLOCKED_REASONS: dict[str, str] = {
    "query_multi_store_comparison": "需区域运营经理或总部经营分析总监权限",
    "approve_replenishment_request": "需区域运营经理或总部经营分析总监权限",
    "query_hq_region_overview": "仅总部经营分析总监可见",
}


def verify_hmac_headers(encoded_ctx: str | None, signature: str | None, max_age_seconds: int = 3600) -> MCPUserContext:
    """Verify HMAC-SHA256 signed UserContext headers and return immutable MCPUserContext."""
    if not encoded_ctx or not signature:
        raise PermissionError("Missing zero-trust context headers (X-User-Context / X-Context-Signature)")

    settings = get_mcp_settings()
    expected_sig = hmac.new(
        settings.MCP_CONTEXT_HMAC_SECRET.encode("utf-8"),
        encoded_ctx.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(expected_sig, signature.strip()):
        raise PermissionError("Invalid X-Context-Signature: zero-trust context tampered or untrusted")

    try:
        raw_bytes = base64.urlsafe_b64decode(encoded_ctx.encode("ascii"))
        payload = json.loads(raw_bytes.decode("utf-8"))
        user_ctx = MCPUserContext(**payload)
    except Exception as exc:
        raise PermissionError(f"Malformed X-User-Context payload: {exc}") from exc

    if user_ctx.ts is not None and abs(int(time.time()) - user_ctx.ts) > max_age_seconds:
        raise PermissionError("Expired X-User-Context timestamp")

    return user_ctx


def set_current_user_context(user_ctx: MCPUserContext | None):
    return _current_user_ctx.set(user_ctx)


def reset_current_user_context(token) -> None:
    _current_user_ctx.reset(token)


def get_current_user_context() -> MCPUserContext | None:
    return _current_user_ctx.get()


def is_tool_allowed(role: RoleType, tool_name: str) -> bool:
    return tool_name in ROLE_ALLOWED_TOOLS.get(role, set())


def build_capabilities_dict(user_ctx: MCPUserContext, visible_stores: list[dict[str, str]]) -> dict:
    allowed = ROLE_ALLOWED_TOOLS[user_ctx.role]
    visible_tools = [
        {
            "name": name,
            "description": meta["description"],
            "category": meta["category"],
        }
        for name, meta in TOOL_META.items()
        if name in allowed
    ]
    blocked_tools = [
        {
            "name": name,
            "reason": BLOCKED_REASONS.get(name, "当前角色无权访问"),
        }
        for name in TOOL_META
        if name not in allowed
    ]
    return {
        "injected_context": {
            "user_id": user_ctx.user_id,
            "username": user_ctx.username,
            "display_name": user_ctx.display_name,
            "role": user_ctx.role,
            "store_code": user_ctx.store_code,
            "region_code": user_ctx.region_code,
            "context_transport": "hmac_signed_header_bypass",
        },
        "visible_stores": visible_stores,
        "visible_tools": visible_tools,
        "blocked_tools": blocked_tools,
        "resources": [
            "store://summary/daily",
            "store://inventory/alerts",
            "auth://current/capabilities",
        ],
    }
