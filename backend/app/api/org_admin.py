from datetime import date, datetime, timedelta, timezone
import math
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.deps import get_current_user
from backend.app.core.security import UserContext
from backend.app.db.models import AuditLog, Ingredient, Region, Store, StoreInventory, UserAccount
from backend.app.db.session import get_rw_session_factory
from backend.app.services.cache_service import invalidate_store_caches

router = APIRouter(prefix="/api/v1/org", tags=["org-admin"])

ORG_AUDIT_ACTIONS = (
    "store_create",
    "store_update",
    "store_transfer_manager",
    "user_promote",
    "manager_reassign_stores",
)


async def require_hq_director(user_ctx: UserContext = Depends(get_current_user)) -> UserContext:
    """Strict zero-trust guard: only hq_director can access organization management."""
    if user_ctx.role != "hq_director":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "FORBIDDEN_ROLE",
                "message": "零信任拦截：仅总部经营分析总监 (hq_director) 可访问门店与人事组织管理接口。",
            },
        )
    return user_ctx


class CreateStoreRequest(BaseModel):
    store_code: str = Field(min_length=2, max_length=32)
    store_name: str = Field(min_length=1, max_length=128)
    region_code: str = Field(min_length=1, max_length=32)
    region_name: str = Field(min_length=1, max_length=64)
    city: str = Field(min_length=1, max_length=64)
    address: str = Field(min_length=1, max_length=255)
    latitude: float = Field(ge=-90.0, le=90.0)
    longitude: float = Field(ge=-180.0, le=180.0)
    manager_user_id: str | None = Field(default=None, max_length=32)
    region_manager_user_id: str | None = Field(default=None, max_length=32)

    @field_validator("store_code", "region_code")
    @classmethod
    def normalize_code(cls, v: str) -> str:
        clean = v.strip().upper()
        if not clean:
            raise ValueError("编码不能为空")
        return clean

    @field_validator("store_name", "region_name", "city", "address")
    @classmethod
    def strip_text(cls, v: str) -> str:
        clean = v.strip()
        if not clean:
            raise ValueError("字段内容不能为空")
        return clean

    @field_validator("latitude", "longitude")
    @classmethod
    def check_finite(cls, v: float) -> float:
        if not math.isfinite(v):
            raise ValueError("经纬度必须为有效数值")
        return round(v, 6)


class UpdateStoreRequest(BaseModel):
    store_name: str = Field(min_length=2, max_length=128)
    region_code: str = Field(min_length=2, max_length=32)
    region_name: str = Field(min_length=2, max_length=64)
    city: str = Field(min_length=1, max_length=64)
    address: str = Field(min_length=2, max_length=255)
    latitude: float = Field(ge=-90.0, le=90.0)
    longitude: float = Field(ge=-180.0, le=180.0)
    status: Literal["open", "paused", "closed"] = "open"

    @field_validator("region_code")
    @classmethod
    def normalize_region_code(cls, v: str) -> str:
        clean = v.strip().upper()
        if not clean:
            raise ValueError("大区编码不能为空")
        return clean

    @field_validator("store_name", "region_name", "city", "address")
    @classmethod
    def strip_update_text(cls, v: str) -> str:
        clean = v.strip()
        if not clean:
            raise ValueError("字段内容不能为空")
        return clean

    @field_validator("latitude", "longitude")
    @classmethod
    def check_update_finite(cls, v: float) -> float:
        if not math.isfinite(v):
            raise ValueError("经纬度必须为有效数值")
        return round(v, 6)


class AssignManagerRequest(BaseModel):
    manager_user_id: str = Field(min_length=1, max_length=32)
    note: str | None = Field(default=None, max_length=255)


class PromoteStaffRequest(BaseModel):
    target_role: Literal["region_manager", "store_manager"]
    region_code: str = Field(min_length=1, max_length=32)
    assign_store_codes: list[str] | None = None

    @field_validator("region_code")
    @classmethod
    def normalize_region(cls, v: str) -> str:
        clean = v.strip().upper()
        if not clean:
            raise ValueError("大区编码不能为空")
        return clean


class TransferManagerStoresRequest(BaseModel):
    from_manager_user_id: str = Field(min_length=1, max_length=32)
    to_manager_user_id: str = Field(min_length=1, max_length=32)
    store_codes: list[str] = Field(min_length=1)
    note: str | None = Field(default=None, max_length=255)


def _format_dt(dt: datetime | None) -> str:
    if dt is None:
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if dt.tzinfo is None:
        return dt.isoformat() + "Z"
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _serialize_store(store: Store, users_by_id: dict[str, UserAccount]) -> dict[str, Any]:
    mgr = users_by_id.get(store.manager_user_id) if store.manager_user_id else None
    rmgr = users_by_id.get(store.region_manager_user_id) if store.region_manager_user_id else None
    return {
        "store_code": store.store_code,
        "store_name": store.store_name,
        "region_code": store.region_code,
        "region_name": store.region_name,
        "city": store.city,
        "address": store.address,
        "latitude": store.latitude,
        "longitude": store.longitude,
        "status": store.status,
        "manager_user_id": store.manager_user_id,
        "manager_name": mgr.display_name if mgr else None,
        "region_manager_user_id": store.region_manager_user_id,
        "region_manager_name": rmgr.display_name if rmgr else None,
    }


def _serialize_staff(user: UserAccount, stores: list[Store]) -> dict[str, Any]:
    if user.role == "region_manager":
        managed = sorted(s.store_code for s in stores if s.region_manager_user_id == user.user_id)
    elif user.role == "store_manager":
        managed = sorted(s.store_code for s in stores if s.manager_user_id == user.user_id)
    else:
        managed = []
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
        "managed_store_codes": managed,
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


def _add_audit_log(
    session: AsyncSession,
    actor: UserContext,
    action: str,
    target_type: str,
    target_id: str,
    summary: str,
    detail_json: dict[str, Any] | None = None,
) -> None:
    session.add(
        AuditLog(
            actor_user_id=actor.user_id,
            actor_name=actor.display_name,
            actor_role=actor.role,
            action=action,
            target_type=target_type,
            target_id=target_id,
            summary=summary[:255],
            detail_json=detail_json,
        )
    )


@router.get("/overview")
async def org_overview(_user_ctx: UserContext = Depends(require_hq_director)):
    """Return all regions, stores, staff (with managed_store_codes), and recent org audit logs."""
    factory = get_rw_session_factory()
    async with factory() as session:
        regions = list((await session.scalars(select(Region).order_by(Region.region_code))).all())
        stores = list((await session.scalars(select(Store).order_by(Store.store_code))).all())
        users = list((await session.scalars(select(UserAccount).order_by(UserAccount.user_id))).all())
        audits = list(
            (
                await session.scalars(
                    select(AuditLog)
                    .where(AuditLog.action.in_(ORG_AUDIT_ACTIONS))
                    .order_by(AuditLog.id.desc())
                    .limit(20)
                )
            ).all()
        )
        users_by_id = {u.user_id: u for u in users}
        return {
            "regions": [{"region_code": r.region_code, "region_name": r.region_name} for r in regions],
            "stores": [_serialize_store(s, users_by_id) for s in stores],
            "staff": [_serialize_staff(u, stores) for u in users],
            "recent_audits": [_serialize_audit(a) for a in audits],
        }


@router.post("/stores")
async def create_store(
    body: CreateStoreRequest,
    user_ctx: UserContext = Depends(require_hq_director),
):
    """Expand chain with a new store, initialize default inventory, and refresh caches."""
    factory = get_rw_session_factory()
    async with factory() as session:
        existing = await session.scalar(select(Store).where(Store.store_code == body.store_code))
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "STORE_EXISTS", "message": f"门店编码 {body.store_code} 已存在"},
            )

        mgr_id = body.manager_user_id.strip() if body.manager_user_id else None
        rmgr_id = body.region_manager_user_id.strip() if body.region_manager_user_id else None

        mgr_user: UserAccount | None = None
        if mgr_id:
            mgr_user = await session.scalar(select(UserAccount).where(UserAccount.user_id == mgr_id))
            if mgr_user is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"code": "MANAGER_NOT_FOUND", "message": f"指定店长账号 {mgr_id} 不存在"},
                )
            if not mgr_user.is_active:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={"code": "MANAGER_INACTIVE", "message": f"账号 {mgr_user.display_name} 已停用"},
                )
            if mgr_user.role in ("hq_director", "system_admin"):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={"code": "INVALID_MANAGER_ROLE", "message": "不能将总部总监或系统管理员设为门店店长"},
                )

        rmgr_user: UserAccount | None = None
        if rmgr_id:
            rmgr_user = await session.scalar(select(UserAccount).where(UserAccount.user_id == rmgr_id))
            if rmgr_user is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"code": "REGION_MANAGER_NOT_FOUND", "message": f"指定区域经理 {rmgr_id} 不存在"},
                )
            if not rmgr_user.is_active or rmgr_user.role != "region_manager":
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={"code": "INVALID_REGION_MANAGER", "message": "所属区域经理必须为在职的 region_manager"},
                )

        region = await session.scalar(select(Region).where(Region.region_code == body.region_code))
        if region is None:
            region = Region(region_code=body.region_code, region_name=body.region_name)
            session.add(region)
            await session.flush()

        new_store = Store(
            store_code=body.store_code,
            store_name=body.store_name,
            region_code=region.region_code,
            region_name=region.region_name,
            city=body.city,
            address=body.address,
            latitude=body.latitude,
            longitude=body.longitude,
            status="open",
            manager_user_id=mgr_id,
            region_manager_user_id=rmgr_id,
        )
        session.add(new_store)
        await session.flush()

        # Initialize default safety inventory for all existing ingredients
        ingredients = list((await session.scalars(select(Ingredient).order_by(Ingredient.ingredient_code))).all())
        default_expiry = date.today() + timedelta(days=10)
        for ing in ingredients:
            session.add(
                StoreInventory(
                    store_code=new_store.store_code,
                    ingredient_code=ing.ingredient_code,
                    current_stock_qty=40.0,
                    safety_stock_qty=20.0,
                    surplus_threshold_qty=35.0,
                    nearest_expiry_date=default_expiry,
                )
            )

        if mgr_user is not None:
            # Unbind any previously managed store if transferring from an existing store
            prev_stores = (
                await session.scalars(select(Store).where(Store.manager_user_id == mgr_user.user_id))
            ).all()
            for ps in prev_stores:
                if ps.store_code != new_store.store_code:
                    ps.manager_user_id = None
            mgr_user.role = "store_manager"
            mgr_user.store_code = new_store.store_code
            mgr_user.region_code = new_store.region_code
            mgr_user.title = f"{new_store.store_name} · 店长"

        _add_audit_log(
            session,
            actor=user_ctx,
            action="store_create",
            target_type="store",
            target_id=new_store.store_code,
            summary=f"扩张新店 {new_store.store_name}（{new_store.store_code} · {new_store.city}），初始化 {len(ingredients)} 项食材安全库存",
            detail_json={
                "store_code": new_store.store_code,
                "region_code": new_store.region_code,
                "city": new_store.city,
                "latitude": new_store.latitude,
                "longitude": new_store.longitude,
                "manager_user_id": mgr_id,
                "region_manager_user_id": rmgr_id,
                "inventory_items": len(ingredients),
            },
        )
        await session.commit()

        users_by_id: dict[str, UserAccount] = {}
        if mgr_user is not None:
            users_by_id[mgr_user.user_id] = mgr_user
        if rmgr_user is not None:
            users_by_id[rmgr_user.user_id] = rmgr_user
        payload = _serialize_store(new_store, users_by_id)

    await invalidate_store_caches(body.store_code)
    return payload


@router.post("/stores/{store_code}/update")
@router.put("/stores/{store_code}")
async def update_store(
    store_code: str,
    body: UpdateStoreRequest,
    user_ctx: UserContext = Depends(require_hq_director),
):
    """Update store metadata (name, city, address, region, coordinates, status) and refresh map/cache."""
    clean_store_code = store_code.strip().upper()
    factory = get_rw_session_factory()
    async with factory() as session:
        store = await session.scalar(select(Store).where(Store.store_code == clean_store_code))
        if store is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "STORE_NOT_FOUND", "message": f"门店 {clean_store_code} 不存在"},
            )

        before_snapshot = {
            "store_name": store.store_name,
            "city": store.city,
            "address": store.address,
            "region_code": store.region_code,
            "latitude": store.latitude,
            "longitude": store.longitude,
            "status": store.status,
        }

        region = await session.scalar(select(Region).where(Region.region_code == body.region_code))
        if region is None:
            region = Region(region_code=body.region_code, region_name=body.region_name)
            session.add(region)
            await session.flush()

        store.store_name = body.store_name
        store.region_code = region.region_code
        store.region_name = region.region_name
        store.city = body.city
        store.address = body.address
        store.latitude = body.latitude
        store.longitude = body.longitude
        store.status = body.status

        # Keep assigned store manager's title & region synchronized
        users_by_id: dict[str, UserAccount] = {}
        if store.manager_user_id:
            mgr_user = await session.scalar(
                select(UserAccount).where(UserAccount.user_id == store.manager_user_id)
            )
            if mgr_user is not None:
                mgr_user.region_code = region.region_code
                if mgr_user.role == "store_manager":
                    mgr_user.title = f"{store.store_name} · 店长"
                users_by_id[mgr_user.user_id] = mgr_user
        if store.region_manager_user_id:
            rmgr_user = await session.scalar(
                select(UserAccount).where(UserAccount.user_id == store.region_manager_user_id)
            )
            if rmgr_user is not None:
                users_by_id[rmgr_user.user_id] = rmgr_user

        _add_audit_log(
            session,
            user_ctx,
            action="store_update",
            target_type="store",
            target_id=store.store_code,
            summary=(
                f"更新门店 {store.store_code}「{store.store_name}」信息"
                f"（{store.city}，坐标 {store.latitude:.4f}, {store.longitude:.4f}）"
            ),
            detail_json={
                "before": before_snapshot,
                "after": {
                    "store_name": store.store_name,
                    "city": store.city,
                    "address": store.address,
                    "region_code": store.region_code,
                    "latitude": store.latitude,
                    "longitude": store.longitude,
                    "status": store.status,
                },
            },
        )
        await session.commit()
        payload = _serialize_store(store, users_by_id)

    await invalidate_store_caches(clean_store_code)
    return payload


@router.post("/stores/{store_code}/assign-manager")
async def assign_store_manager(
    store_code: str,
    body: AssignManagerRequest,
    user_ctx: UserContext = Depends(require_hq_director),
):
    """Atomically hand over a store to a designated store manager."""
    clean_store_code = store_code.strip().upper()
    target_uid = body.manager_user_id.strip()

    factory = get_rw_session_factory()
    async with factory() as session:
        store = await session.scalar(select(Store).where(Store.store_code == clean_store_code))
        if store is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "STORE_NOT_FOUND", "message": f"门店 {clean_store_code} 不存在"},
            )

        target_user = await session.scalar(select(UserAccount).where(UserAccount.user_id == target_uid))
        if target_user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "USER_NOT_FOUND", "message": f"员工 {target_uid} 不存在"},
            )
        if not target_user.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"code": "USER_INACTIVE", "message": f"账号 {target_user.display_name} 已停用，无法担任店长"},
            )
        if target_user.role in ("hq_director", "system_admin"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"code": "INVALID_TARGET_ROLE", "message": "禁止将总部总监或系统管理员指派为单店店长"},
            )

        old_manager_id = store.manager_user_id

        # If target_user previously managed a different store, release that store's binding
        prev_managed = (
            await session.scalars(
                select(Store).where(
                    Store.manager_user_id == target_user.user_id,
                    Store.store_code != store.store_code,
                )
            )
        ).all()
        for prev_st in prev_managed:
            prev_st.manager_user_id = None

        # If target_user was a region_manager, release their regional store assignments
        if target_user.role == "region_manager":
            prev_regional = (
                await session.scalars(select(Store).where(Store.region_manager_user_id == target_user.user_id))
            ).all()
            for rs in prev_regional:
                rs.region_manager_user_id = None

        store.manager_user_id = target_user.user_id
        target_user.role = "store_manager"
        target_user.store_code = store.store_code
        target_user.region_code = store.region_code
        target_user.title = f"{store.store_name} · 店长"

        if old_manager_id and old_manager_id != target_user.user_id:
            old_user = await session.scalar(select(UserAccount).where(UserAccount.user_id == old_manager_id))
            if old_user is not None and old_user.role == "store_manager":
                other_store = await session.scalar(
                    select(Store).where(
                        Store.manager_user_id == old_user.user_id,
                        Store.store_code != store.store_code,
                    )
                )
                if other_store is None:
                    old_user.store_code = "UNASSIGNED"
                    old_user.title = "待分配门店 · 店长"

        _add_audit_log(
            session,
            actor=user_ctx,
            action="store_transfer_manager",
            target_type="store",
            target_id=store.store_code,
            summary=f"门店 {store.store_name}（{store.store_code}）店长移交至 {target_user.display_name}（{target_user.user_id}）",
            detail_json={
                "store_code": store.store_code,
                "old_manager_user_id": old_manager_id,
                "new_manager_user_id": target_user.user_id,
                "note": body.note,
            },
        )
        await session.commit()

        users = list((await session.scalars(select(UserAccount))).all())
        users_by_id = {u.user_id: u for u in users}
        payload = _serialize_store(store, users_by_id)

    await invalidate_store_caches(clean_store_code)
    return payload


@router.post("/staff/{user_id}/promote")
async def promote_staff(
    user_id: str,
    body: PromoteStaffRequest,
    user_ctx: UserContext = Depends(require_hq_director),
):
    """Promote a store manager to region_manager (or adjust role/region) and optionally assign stores."""
    target_uid = user_id.strip()
    factory = get_rw_session_factory()
    async with factory() as session:
        target_user = await session.scalar(select(UserAccount).where(UserAccount.user_id == target_uid))
        if target_user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "USER_NOT_FOUND", "message": f"员工 {target_uid} 不存在"},
            )
        if target_user.role in ("hq_director", "system_admin"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"code": "PROTECTED_ROLE", "message": "不可通过此接口调整总部总监或系统管理员职级"},
            )
        if not target_user.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"code": "USER_INACTIVE", "message": f"账号 {target_user.display_name} 已停用"},
            )

        region = await session.scalar(select(Region).where(Region.region_code == body.region_code))
        if region is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "REGION_NOT_FOUND", "message": f"大区 {body.region_code} 不存在"},
            )

        old_role = target_user.role
        clean_assign_codes = list(
            dict.fromkeys(c.strip().upper() for c in (body.assign_store_codes or []) if c.strip())
        )

        if body.target_role == "region_manager":
            # Unbind previous single-store manager slot
            prev_managed = (
                await session.scalars(select(Store).where(Store.manager_user_id == target_user.user_id))
            ).all()
            for st in prev_managed:
                st.manager_user_id = None

            target_user.role = "region_manager"
            target_user.region_code = region.region_code
            target_user.store_code = f"{region.region_code}_ALL"
            target_user.title = f"{region.region_name} · 区域运营经理"

            if clean_assign_codes:
                stores_to_assign = list(
                    (await session.scalars(select(Store).where(Store.store_code.in_(clean_assign_codes)))).all()
                )
                found_codes = {s.store_code for s in stores_to_assign}
                missing = [c for c in clean_assign_codes if c not in found_codes]
                if missing:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail={"code": "STORE_NOT_FOUND", "message": f"划拨门店不存在：{', '.join(missing)}"},
                    )
                for st in stores_to_assign:
                    st.region_manager_user_id = target_user.user_id
                    if st.region_code != region.region_code:
                        st.region_code = region.region_code
                        st.region_name = region.region_name
        else:
            # Adjust to store_manager
            prev_regional = (
                await session.scalars(select(Store).where(Store.region_manager_user_id == target_user.user_id))
            ).all()
            for st in prev_regional:
                st.region_manager_user_id = None

            target_user.role = "store_manager"
            target_user.region_code = region.region_code
            if len(clean_assign_codes) == 1:
                st = await session.scalar(select(Store).where(Store.store_code == clean_assign_codes[0]))
                if st is None:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail={"code": "STORE_NOT_FOUND", "message": f"门店 {clean_assign_codes[0]} 不存在"},
                    )
                st.manager_user_id = target_user.user_id
                target_user.store_code = st.store_code
                target_user.region_code = st.region_code
                target_user.title = f"{st.store_name} · 店长"
            else:
                current_managed = await session.scalar(
                    select(Store).where(Store.manager_user_id == target_user.user_id)
                )
                if current_managed is None:
                    target_user.store_code = "UNASSIGNED"
                    target_user.title = "待分配门店 · 店长"

        _add_audit_log(
            session,
            actor=user_ctx,
            action="user_promote",
            target_type="user",
            target_id=target_user.user_id,
            summary=(
                f"员工 {target_user.display_name}（{target_user.user_id}）"
                f"职级调整：{old_role} → {body.target_role}（{region.region_name}）"
            ),
            detail_json={
                "user_id": target_user.user_id,
                "old_role": old_role,
                "new_role": body.target_role,
                "region_code": region.region_code,
                "assign_store_codes": clean_assign_codes,
            },
        )
        await session.commit()
        all_stores = list((await session.scalars(select(Store).order_by(Store.store_code))).all())
        payload = _serialize_staff(target_user, all_stores)

    await invalidate_store_caches()
    return payload


@router.post("/managers/transfer-stores")
async def transfer_manager_stores(
    body: TransferManagerStoresRequest,
    user_ctx: UserContext = Depends(require_hq_director),
):
    """Remove specified stores from one region manager and reassign them to another region manager."""
    from_uid = body.from_manager_user_id.strip()
    to_uid = body.to_manager_user_id.strip()
    clean_codes = list(dict.fromkeys(c.strip().upper() for c in body.store_codes if c.strip()))

    if not clean_codes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "EMPTY_STORES", "message": "请至少选择一家需要划转的门店"},
        )
    if from_uid == to_uid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "SAME_MANAGER", "message": "转出区域经理与接收区域经理不能为同一人"},
        )

    factory = get_rw_session_factory()
    async with factory() as session:
        from_mgr = await session.scalar(select(UserAccount).where(UserAccount.user_id == from_uid))
        to_mgr = await session.scalar(select(UserAccount).where(UserAccount.user_id == to_uid))

        if from_mgr is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "FROM_MANAGER_NOT_FOUND", "message": f"转出经理 {from_uid} 不存在"},
            )
        if to_mgr is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "TO_MANAGER_NOT_FOUND", "message": f"接收经理 {to_uid} 不存在"},
            )
        if from_mgr.role != "region_manager":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"code": "INVALID_FROM_MANAGER", "message": f"{from_mgr.display_name} 不是区域经理 (region_manager)"},
            )
        if to_mgr.role != "region_manager" or not to_mgr.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"code": "INVALID_TO_MANAGER", "message": f"{to_mgr.display_name} 不是在职的区域经理 (region_manager)"},
            )

        stores = list((await session.scalars(select(Store).where(Store.store_code.in_(clean_codes)))).all())
        store_map = {s.store_code: s for s in stores}
        missing = [c for c in clean_codes if c not in store_map]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "STORE_NOT_FOUND", "message": f"门店不存在：{', '.join(missing)}"},
            )

        not_owned = [c for c in clean_codes if store_map[c].region_manager_user_id != from_uid]
        if not_owned:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "STORE_NOT_OWNED_BY_MANAGER",
                    "message": f"门店 {', '.join(not_owned)} 当前不属于 {from_mgr.display_name} 管辖",
                },
            )

        to_region = await session.scalar(select(Region).where(Region.region_code == to_mgr.region_code))
        for code in clean_codes:
            st = store_map[code]
            st.region_manager_user_id = to_mgr.user_id
            if st.region_code != to_mgr.region_code:
                st.region_code = to_mgr.region_code
                if to_region is not None:
                    st.region_name = to_region.region_name

        _add_audit_log(
            session,
            actor=user_ctx,
            action="manager_reassign_stores",
            target_type="user",
            target_id=f"{from_mgr.user_id}->{to_mgr.user_id}",
            summary=(
                f"将 {', '.join(clean_codes)} 从 {from_mgr.display_name} 名下划转至 "
                f"{to_mgr.display_name} 管理"
            ),
            detail_json={
                "from_manager_user_id": from_mgr.user_id,
                "to_manager_user_id": to_mgr.user_id,
                "store_codes": clean_codes,
                "target_region_code": to_mgr.region_code,
                "note": body.note,
            },
        )
        await session.commit()

    await invalidate_store_caches()
    return {
        "transferred_store_codes": clean_codes,
        "from_manager_user_id": from_uid,
        "to_manager_user_id": to_uid,
        "count": len(clean_codes),
    }
