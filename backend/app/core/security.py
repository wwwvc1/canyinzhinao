import base64
import hashlib
import hmac
import json
import time
from datetime import datetime, timedelta, timezone
from typing import Literal

import bcrypt
import jwt
from pydantic import BaseModel

from backend.app.core.config import get_settings

RoleType = Literal["store_manager", "region_manager", "hq_director", "system_admin"]


class UserContext(BaseModel):
    """Immutable authenticated user context injected via JWT and HMAC-signed MCP headers."""

    user_id: str
    username: str
    display_name: str
    title: str
    role: RoleType
    store_code: str
    store_name: str
    region_code: str
    region_name: str


DEMO_ACCOUNTS: dict[RoleType, UserContext] = {
    "store_manager": UserContext(
        user_id="U001",
        username="lin_zhiyuan",
        display_name="林志远",
        title="上海静安旗舰店 · 店长",
        role="store_manager",
        store_code="S001",
        store_name="上海静安旗舰店",
        region_code="EAST",
        region_name="华东大区",
    ),
    "region_manager": UserContext(
        user_id="U002",
        username="zhou_ming",
        display_name="周明",
        title="华东大区 · 区域运营经理",
        role="region_manager",
        store_code="EAST_ALL",
        store_name="华东大区（4家门店）",
        region_code="EAST",
        region_name="华东大区",
    ),
    "hq_director": UserContext(
        user_id="U003",
        username="chen_siyu",
        display_name="陈思语",
        title="全国总部 · 经营分析总监",
        role="hq_director",
        store_code="ALL",
        store_name="全国全门店（5家）",
        region_code="ALL",
        region_name="全国总部",
    ),
    "system_admin": UserContext(
        user_id="U000",
        username="admin",
        display_name="系统管理员",
        title="平台运维中心 · 系统管理员",
        role="system_admin",
        store_code="SYSTEM",
        store_name="平台运行监控中心",
        region_code="SYSTEM",
        region_name="全局系统运维",
    ),
}


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using bcrypt."""
    return bcrypt.hashpw(plain_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against a bcrypt hash."""
    return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))


def create_access_token(user: UserContext) -> str:
    """Issue a signed HS256 JWT containing the verified UserContext."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user.user_id,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.JWT_EXPIRE_MINUTES)).timestamp()),
        "user": user.model_dump(),
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm="HS256")


def decode_access_token(token: str) -> UserContext:
    """Decode and validate an HS256 JWT token into UserContext."""
    settings = get_settings()
    payload = jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=["HS256"])
    user_data = payload.get("user")
    if not isinstance(user_data, dict):
        raise jwt.InvalidTokenError("Missing user claims")
    return UserContext(**user_data)


def sign_mcp_context(user: UserContext) -> dict[str, str]:
    """Produce zero-trust HMAC-SHA256 signed headers for bypassing context to MCP Server."""
    settings = get_settings()
    envelope = {
        **user.model_dump(),
        "ts": int(time.time()),
    }
    raw_json = json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    encoded_ctx = base64.urlsafe_b64encode(raw_json).decode("ascii")
    signature = hmac.new(
        settings.MCP_CONTEXT_HMAC_SECRET.encode("utf-8"),
        encoded_ctx.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return {
        "X-User-Context": encoded_ctx,
        "X-Context-Signature": signature,
    }


def build_thread_id(user: UserContext, session_id: str) -> str:
    """Build strictly isolated LangGraph thread_id namespace."""
    return f"tenant:{user.region_code}:{user.store_code}:{user.role}:{session_id}"
