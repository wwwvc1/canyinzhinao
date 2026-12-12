from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from backend.app.api.deps import get_current_user
from backend.app.core.security import UserContext
from backend.app.db.models import Ingredient, LossRecord, ReplenishmentRequest, Store, StoreInventory
from backend.app.db.session import get_rw_session_factory
from backend.app.services.cache_service import (
    ChartType,
    PresetType,
    compute_chart_detail,
    compute_store_compare,
    get_dashboard_overview_cached,
    invalidate_store_caches,
)

router = APIRouter(prefix="/api/v1", tags=["operations"])


class ReplenishmentDecisionRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    comment: str | None = Field(default=None, max_length=255)


def _serialize_replenishment(req: ReplenishmentRequest) -> dict:
    return {
        "id": req.id,
        "request_no": req.request_no,
        "source_store_code": req.source_store_code,
        "source_store_name": req.source_store_name,
        "target_store_code": req.target_store_code,
        "target_store_name": req.target_store_name,
        "ingredient_code": req.ingredient_code,
        "ingredient_name": req.ingredient_name,
        "quantity": req.quantity,
        "unit": req.unit,
        "reason": req.reason,
        "status": req.status,
        "created_by": req.created_by,
        "approved_by": req.approved_by,
        "approval_comment": req.approval_comment,
        "created_at": req.created_at.isoformat() + "Z",
        "updated_at": req.updated_at.isoformat() + "Z",
    }


async def _scoped_store_codes(session, user_ctx: UserContext) -> tuple[list[str], dict[str, str]]:
    if user_ctx.role == "store_manager":
        stores = (
            await session.scalars(
                select(Store).where(Store.store_code == user_ctx.store_code).order_by(Store.store_code)
            )
        ).all()
    elif user_ctx.role == "region_manager":
        stores = (
            await session.scalars(
                select(Store)
                .where(Store.region_manager_user_id == user_ctx.user_id)
                .order_by(Store.store_code)
            )
        ).all()
        if not stores:
            stores = (
                await session.scalars(
                    select(Store)
                    .where(Store.region_code == user_ctx.region_code)
                    .order_by(Store.store_code)
                )
            ).all()
    else:
        stores = (await session.scalars(select(Store).order_by(Store.store_code))).all()
    return [s.store_code for s in stores], {s.store_code: s.store_name for s in stores}


@router.get("/dashboard/overview")
async def dashboard_overview(
    days: int = Query(default=7, ge=1, le=30),
    store_code: str | None = Query(default=None),
    user_ctx: UserContext = Depends(get_current_user),
):
    """Return role-scoped (optionally single-store filtered) KPIs and chart series."""
    return await get_dashboard_overview_cached(user_ctx, days=days, store_code=store_code)


@router.get("/dashboard/chart-detail")
async def dashboard_chart_detail(
    chart_type: ChartType = Query(...),
    store_code: str | None = Query(default=None),
    preset: PresetType = Query(default="7d"),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    compare_enabled: bool = Query(default=False),
    compare_date_from: str | None = Query(default=None),
    compare_date_to: str | None = Query(default=None),
    user_ctx: UserContext = Depends(get_current_user),
):
    """Return drill-down chart data with single-date/range filtering and A/B period comparison."""
    return await compute_chart_detail(
        user_ctx,
        chart_type=chart_type,
        store_code=store_code,
        preset=preset,
        date_from=date_from,
        date_to=date_to,
        compare_enabled=compare_enabled,
        compare_date_from=compare_date_from,
        compare_date_to=compare_date_to,
    )


@router.get("/dashboard/store-compare")
async def dashboard_store_compare(
    store_codes: str = Query(..., description="逗号分隔的至少2个门店编码，如 S001,S002"),
    preset: PresetType = Query(default="7d"),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    user_ctx: UserContext = Depends(get_current_user),
):
    """Return multi-store / head-to-head comparison metrics (region_manager & hq_director only)."""
    return await compute_store_compare(
        user_ctx,
        store_codes=store_codes,
        preset=preset,
        date_from=date_from,
        date_to=date_to,
    )


@router.get("/alerts/loss")
async def list_loss_alerts(user_ctx: UserContext = Depends(get_current_user)):
    """List role-scoped inventory & abnormal loss alerts with one-click AI attribution prompts."""
    today = date.today()
    three_days_ago = today - timedelta(days=2)
    factory = get_rw_session_factory()

    async with factory() as session:
        store_codes, store_map = await _scoped_store_codes(session, user_ctx)

        loss_rows = (
            await session.execute(
                select(LossRecord, Ingredient)
                .join(Ingredient, LossRecord.ingredient_code == Ingredient.ingredient_code)
                .where(
                    LossRecord.store_code.in_(store_codes),
                    LossRecord.record_date >= three_days_ago,
                    LossRecord.severity.in_(["high", "medium"]),
                )
                .order_by(LossRecord.record_date.desc())
            )
        ).all()

        inv_rows = (
            await session.scalars(
                select(StoreInventory).where(StoreInventory.store_code.in_(store_codes))
            )
        ).all()
        inv_map = {(r.store_code, r.ingredient_code): r for r in inv_rows}

        # Aggregate per (store_code, ingredient_code)
        items = []
        grouped_clean: dict[tuple[str, str], dict] = {}
        for rec, ing in loss_rows:
            key = (rec.store_code, rec.ingredient_code)
            inv = inv_map.get(key)
            baseline_qty = rec.theoretical_usage_qty * (ing.baseline_loss_rate_pct / 100.0)
            excess = max(0.0, rec.loss_qty - baseline_qty)
            if key not in grouped_clean:
                grouped_clean[key] = {
                    "alert_id": f"ALT-{rec.store_code}-{rec.ingredient_code}",
                    "store_code": rec.store_code,
                    "store_name": store_map.get(rec.store_code, rec.store_code),
                    "ingredient_code": rec.ingredient_code,
                    "ingredient_name": ing.ingredient_name,
                    "current_stock_kg": round(inv.current_stock_qty, 2) if inv else 0.0,
                    "safety_stock_kg": round(inv.safety_stock_qty, 2) if inv else 20.0,
                    "_rates": [rec.loss_rate_pct],
                    "baseline_loss_rate_pct": ing.baseline_loss_rate_pct,
                    "excess_loss_kg": excess,
                    "primary_cause": "冷链温控波动与切配损耗偏高"
                    if (rec.store_code == "S001" and rec.ingredient_code == "ING001")
                    else rec.cause_category,
                    "severity": rec.severity,
                    "recommended_prompt": (
                        f"帮我排查{store_map.get(rec.store_code, rec.store_code)}最近3天"
                        f"{ing.ingredient_name}损耗偏高的原因，并查询附近库存盈余门店申请跨店调拨25kg"
                    ),
                    "detected_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
            else:
                grouped_clean[key]["_rates"].append(rec.loss_rate_pct)
                grouped_clean[key]["excess_loss_kg"] += excess
                if rec.severity == "high":
                    grouped_clean[key]["severity"] = "high"

        for entry in grouped_clean.values():
            rates = entry.pop("_rates")
            entry["actual_loss_rate_pct"] = round(sum(rates) / len(rates), 1)
            entry["excess_loss_kg"] = round(entry["excess_loss_kg"], 1)
            items.append(entry)

        items.sort(key=lambda x: (x["severity"] != "high", -x["actual_loss_rate_pct"]))
        return {"items": items}


@router.get("/replenishment/requests")
async def list_replenishment_requests(user_ctx: UserContext = Depends(get_current_user)):
    """List role-scoped cross-store replenishment requests."""
    factory = get_rw_session_factory()
    async with factory() as session:
        store_codes, _ = await _scoped_store_codes(session, user_ctx)
        rows = (
            await session.scalars(
                select(ReplenishmentRequest)
                .where(
                    ReplenishmentRequest.target_store_code.in_(store_codes)
                    | ReplenishmentRequest.source_store_code.in_(store_codes)
                )
                .order_by(ReplenishmentRequest.id.desc())
                .limit(100)
            )
        ).all()
        return {"items": [_serialize_replenishment(r) for r in rows]}


@router.post("/replenishment/requests/{request_id}/decision")
async def decide_replenishment_request(
    request_id: int,
    body: ReplenishmentDecisionRequest,
    user_ctx: UserContext = Depends(get_current_user),
):
    """Approve or reject a replenishment request (region_manager / hq_director only)."""
    if user_ctx.role == "store_manager":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "FORBIDDEN", "message": "零信任权限限制：门店店长无权审批跨店补货单。"},
        )

    factory = get_rw_session_factory()
    async with factory() as session:
        req = await session.scalar(
            select(ReplenishmentRequest).where(ReplenishmentRequest.id == request_id)
        )
        if not req:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="补货单不存在")

        if user_ctx.role == "region_manager":
            store_codes, _ = await _scoped_store_codes(session, user_ctx)
            if req.target_store_code not in store_codes:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"code": "FORBIDDEN", "message": "无权审批管辖大区外的门店补货单"},
                )

        if req.status != "pending":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"该补货单当前状态为 {req.status}，无法重复审批",
            )

        req.status = body.decision
        req.approved_by = user_ctx.display_name
        req.approval_comment = body.comment or ("同意调拨" if body.decision == "approved" else "驳回申请")

        if body.decision == "approved":
            src_inv = await session.scalar(
                select(StoreInventory).where(
                    StoreInventory.store_code == req.source_store_code,
                    StoreInventory.ingredient_code == req.ingredient_code,
                )
            )
            tgt_inv = await session.scalar(
                select(StoreInventory).where(
                    StoreInventory.store_code == req.target_store_code,
                    StoreInventory.ingredient_code == req.ingredient_code,
                )
            )
            if src_inv and tgt_inv:
                src_inv.current_stock_qty = round(max(0.0, src_inv.current_stock_qty - req.quantity), 2)
                tgt_inv.current_stock_qty = round(tgt_inv.current_stock_qty + req.quantity, 2)

        await session.commit()
        await session.refresh(req)
        result = _serialize_replenishment(req)

    await invalidate_store_caches(req.target_store_code)
    return result
