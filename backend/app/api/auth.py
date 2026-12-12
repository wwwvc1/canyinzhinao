from __future__ import annotations

import re
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.agent.mcp_bridge import fetch_mcp_capabilities
from backend.app.api.deps import get_current_user
from backend.app.core.security import (
    DEMO_ACCOUNTS,
    RoleType,
    UserContext,
    create_access_token,
    hash_password,
    verify_password,
)
from backend.app.db.models import AuditLog, Region, Store, UserAccount
from backend.app.db.session import get_rw_session_factory
from backend.app.services import sms_service

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

USERNAME_REGEX = re.compile(r"^[^\s]{3,32}$")


class DemoLoginRequest(BaseModel):
    role: RoleType


class PasswordLoginRequest(BaseModel):
    identifier: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class SMSSendRequest(BaseModel):
    phone: str = Field(..., min_length=1, max_length=20)
    purpose: Literal["login", "register"] = "login"


class SMSLoginRequest(BaseModel):
    phone: str = Field(..., min_length=1, max_length=20)
    code: str = Field(..., min_length=1, max_length=12)


class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=32)
    password: str = Field(..., min_length=1, max_length=128)
    phone: str = Field(..., min_length=1, max_length=20)
    code: str = Field(..., min_length=1, max_length=12)
    display_name: str = Field(..., min_length=1, max_length=64)


def _safe_verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return verify_password(plain_password, hashed_password)
    except (ValueError, TypeError):
        return False


async def build_user_context(session: AsyncSession, account: UserAccount) -> UserContext:
    """Build immutable UserContext from a persisted UserAccount and live Store/Region rows."""
    role = account.role
    if role == "system_admin" or account.store_code == "SYSTEM":
        store_name = "平台运行监控中心"
        region_name = "全局系统运维"
    elif role == "hq_director" or account.store_code == "ALL":
        total_stores = int(await session.scalar(select(func.count()).select_from(Store)) or 0)
        store_name = f"全国全门店（{total_stores}家）" if total_stores > 0 else "全国全门店"
        region_name = "全国总部"
    elif role == "region_manager" or account.store_code.endswith("_ALL"):
        region = await session.scalar(select(Region).where(Region.region_code == account.region_code))
        region_name = region.region_name if region is not None else account.region_code
        region_stores = int(
            await session.scalar(
                select(func.count()).select_from(Store).where(Store.region_code == account.region_code)
            )
            or 0
        )
        store_name = f"{region_name}（{region_stores}家门店）" if region_stores > 0 else region_name
    elif account.store_code == "UNASSIGNED":
        store_name = "待分配门店"
        region = await session.scalar(select(Region).where(Region.region_code == account.region_code))
        if region is not None:
            region_name = region.region_name
        elif account.region_code == "EAST":
            region_name = "华东大区"
        else:
            region_name = account.region_code
    else:
        store = await session.scalar(select(Store).where(Store.store_code == account.store_code))
        if store is not None:
            store_name = store.store_name
            region_name = store.region_name
        else:
            store_name = account.store_code
            region = await session.scalar(select(Region).where(Region.region_code == account.region_code))
            region_name = region.region_name if region is not None else account.region_code

    return UserContext(
        user_id=account.user_id,
        username=account.username,
        display_name=account.display_name,
        title=account.title,
        role=role,  # type: ignore[arg-type]
        store_code=account.store_code,
        store_name=store_name,
        region_code=account.region_code,
        region_name=region_name,
    )


def _write_audit_log(
    session: AsyncSession,
    account: UserAccount,
    action: str,
    summary: str,
    detail: dict[str, Any] | None = None,
) -> None:
    session.add(
        AuditLog(
            actor_user_id=account.user_id,
            actor_name=account.display_name,
            actor_role=account.role,
            action=action,
            target_type="user",
            target_id=account.user_id,
            summary=summary,
            detail_json=detail,
        )
    )


async def _generate_next_user_id(session: AsyncSession) -> str:
    existing_ids = (await session.scalars(select(UserAccount.user_id))).all()
    max_num = 0
    for uid in existing_ids:
        if uid.startswith("U") and uid[1:].isdigit():
            max_num = max(max_num, int(uid[1:]))
    return f"U{max_num + 1:03d}"


def _build_system_admin_capabilities(user_ctx: UserContext) -> dict[str, Any]:
    """Return safe system operations capabilities for system_admin without failing on empty MCP business tools."""
    return {
        "injected_context": {
            "user_id": user_ctx.user_id,
            "username": user_ctx.username,
            "display_name": user_ctx.display_name,
            "role": user_ctx.role,
            "store_code": user_ctx.store_code,
            "region_code": user_ctx.region_code,
            "context_transport": "jwt_rbac_system_ops",
        },
        "visible_stores": [],
        "visible_tools": [],
        "blocked_tools": [
            {
                "name": "business_analytics_mcp",
                "reason": "系统管理员聚焦平台运行监控与账号治理，业务经营 MCP 工具默认零信任隔离",
            }
        ],
        "resources": [],
        "admin_ops_capabilities": [
            "GET /api/v1/admin/health",
            "GET /api/v1/admin/users",
            "POST /api/v1/admin/users/{user_id}/toggle-active",
            "GET /api/v1/admin/audit-logs",
            "POST /api/v1/admin/cache/refresh",
        ],
    }


@router.post("/login")
async def password_login(req: PasswordLoginRequest):
    """Authenticate via username or phone number plus password."""
    identifier = req.identifier.strip()
    if not identifier:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_IDENTIFIER", "message": "请输入用户名或手机号"},
        )

    factory = get_rw_session_factory()
    async with factory() as session:
        account = await session.scalar(
            select(UserAccount).where(
                or_(UserAccount.username == identifier, UserAccount.phone == identifier)
            )
        )
        if account is None or not _safe_verify_password(req.password, account.password_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "INVALID_CREDENTIALS", "message": "账号或密码错误"},
            )
        if not account.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "ACCOUNT_DISABLED", "message": "该账号已被系统管理员停用，请联系管理员启用"},
            )

        user_ctx = await build_user_context(session, account)
        _write_audit_log(
            session,
            account,
            action="user_login",
            summary=f"{account.display_name}（{account.username}）通过账号密码登录系统",
            detail={"method": "password", "identifier": identifier},
        )
        await session.commit()

    token = create_access_token(user_ctx)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": user_ctx.model_dump(),
    }


@router.post("/sms/send")
async def send_sms_otp(req: SMSSendRequest):
    """Send a 6-digit SMS OTP code with 60-second cooldown rate limiting."""
    try:
        return await sms_service.send_otp(req.phone, req.purpose)
    except (sms_service.InvalidPhoneError, sms_service.InvalidPurposeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_PHONE", "message": str(exc)},
        ) from exc
    except sms_service.SMSRateLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "SMS_RATE_LIMITED", "message": str(exc)},
        ) from exc


@router.post("/login/sms")
async def sms_login(req: SMSLoginRequest):
    """Authenticate via mainland China phone number and 6-digit SMS OTP."""
    try:
        clean_phone = sms_service.validate_phone(req.phone)
    except sms_service.InvalidPhoneError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_PHONE", "message": str(exc)},
        ) from exc

    verified = await sms_service.verify_otp(clean_phone, "login", req.code)
    if not verified:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_SMS_CODE", "message": "手机验证码错误或已过期"},
        )

    factory = get_rw_session_factory()
    async with factory() as session:
        account = await session.scalar(select(UserAccount).where(UserAccount.phone == clean_phone))
        if account is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "PHONE_NOT_REGISTERED", "message": "该手机号尚未注册账号，请先完成注册"},
            )
        if not account.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "ACCOUNT_DISABLED", "message": "该账号已被系统管理员停用，请联系管理员启用"},
            )

        user_ctx = await build_user_context(session, account)
        _write_audit_log(
            session,
            account,
            action="user_login",
            summary=f"{account.display_name}（{account.username}）通过手机验证码登录系统",
            detail={"method": "sms_otp", "phone": clean_phone},
        )
        await session.commit()

    token = create_access_token(user_ctx)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": user_ctx.model_dump(),
    }


@router.post("/register")
async def register_account(req: RegisterRequest):
    """Self-service registration with password + SMS OTP verification."""
    clean_username = req.username.strip()
    clean_display_name = req.display_name.strip()

    if not USERNAME_REGEX.match(clean_username):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_USERNAME", "message": "用户名需为 3~32 位非空白字符"},
        )
    if not clean_display_name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_DISPLAY_NAME", "message": "请输入姓名"},
        )
    if len(req.password) < 6:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "PASSWORD_TOO_SHORT", "message": "密码长度至少需要 6 位"},
        )
    try:
        clean_phone = sms_service.validate_phone(req.phone)
    except sms_service.InvalidPhoneError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_PHONE", "message": str(exc)},
        ) from exc

    verified = await sms_service.verify_otp(clean_phone, "register", req.code)
    if not verified:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_SMS_CODE", "message": "手机验证码错误或已过期"},
        )

    factory = get_rw_session_factory()
    async with factory() as session:
        existing_username = await session.scalar(
            select(UserAccount).where(UserAccount.username == clean_username)
        )
        if existing_username is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "USERNAME_EXISTS", "message": "该用户名已被注册"},
            )

        existing_phone = await session.scalar(select(UserAccount).where(UserAccount.phone == clean_phone))
        if existing_phone is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "PHONE_EXISTS", "message": "该手机号已绑定其他账号"},
            )

        new_user_id = await _generate_next_user_id(session)
        account = UserAccount(
            user_id=new_user_id,
            username=clean_username,
            phone=clean_phone,
            password_hash=hash_password(req.password),
            display_name=clean_display_name,
            title="待分配门店 · 见习店长",
            role="store_manager",
            store_code="UNASSIGNED",
            region_code="EAST",
            is_active=True,
        )
        session.add(account)
        try:
            await session.flush()
        except IntegrityError as exc:
            await session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "ACCOUNT_CONFLICT", "message": "用户名或手机号已存在"},
            ) from exc

        user_ctx = await build_user_context(session, account)
        _write_audit_log(
            session,
            account,
            action="user_register",
            summary=f"新员工 {account.display_name}（{account.username}）完成手机验证码自助注册",
            detail={
                "username": clean_username,
                "phone": clean_phone,
                "role": account.role,
                "store_code": account.store_code,
            },
        )
        await session.commit()

    token = create_access_token(user_ctx)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": user_ctx.model_dump(),
    }


@router.post("/demo-login")
async def demo_login(req: DemoLoginRequest):
    """One-click login for the 4 zero-trust demo roles (prefers live DB account state)."""
    demo_ctx = DEMO_ACCOUNTS.get(req.role)
    if demo_ctx is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported demo role")

    user_ctx = demo_ctx
    try:
        factory = get_rw_session_factory()
        async with factory() as session:
            account = await session.scalar(
                select(UserAccount).where(UserAccount.user_id == demo_ctx.user_id)
            )
            if account is None:
                account = await session.scalar(
                    select(UserAccount).where(UserAccount.username == demo_ctx.username)
                )
            if account is not None:
                if not account.is_active:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail={"code": "ACCOUNT_DISABLED", "message": "该演示账号已被系统管理员停用"},
                    )
                user_ctx = await build_user_context(session, account)
    except HTTPException:
        raise
    except Exception:
        user_ctx = demo_ctx

    token = create_access_token(user_ctx)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": user_ctx.model_dump(),
    }


@router.get("/me")
async def get_me(user_ctx: UserContext = Depends(get_current_user)):
    """Return authenticated user context and live MCP Server dynamic capabilities."""
    if user_ctx.role == "system_admin":
        return {
            "user": user_ctx.model_dump(),
            "mcp_capabilities": _build_system_admin_capabilities(user_ctx),
        }

    try:
        capabilities = await fetch_mcp_capabilities(user_ctx)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "MCP_UNAVAILABLE", "message": f"无法连接独立 MCP Server 获取权限能力：{exc}"},
        ) from exc
    return {
        "user": user_ctx.model_dump(),
        "mcp_capabilities": capabilities,
    }
