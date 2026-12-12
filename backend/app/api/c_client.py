from datetime import date, datetime
import uuid

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from backend.app.db.models import (
    Dish,
    DishBOM,
    Ingredient,
    Member,
    Order,
    OrderItem,
    Store,
    StoreInventory,
)
from backend.app.db.session import get_rw_session_factory
from backend.app.services.cache_service import invalidate_store_caches

router = APIRouter(prefix="/api/v1/c-client", tags=["c-client"])


class OrderItemInput(BaseModel):
    dish_code: str
    quantity: int = Field(ge=1, le=50)


class CreateCClientOrderRequest(BaseModel):
    store_code: str = Field(default="S001")
    table_no: str = Field(default="A12", max_length=32)
    member_code: str | None = Field(default="M001")
    use_coupon: bool = Field(default=True)
    items: list[OrderItemInput] = Field(min_length=1)


@router.get("/menu")
async def get_c_client_menu(store_code: str = Query(default="S001")):
    """Public C-client dine-in menu with real-time today sales count and BOM stock status."""
    today = date.today()
    today_start = datetime(today.year, today.month, today.day, 0, 0, 0)
    factory = get_rw_session_factory()

    async with factory() as session:
        stores = (await session.scalars(select(Store).order_by(Store.store_code))).all()
        target_store = next((s for s in stores if s.store_code == store_code), None)
        if not target_store:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"门店 {store_code} 不存在")

        dishes = (
            await session.scalars(select(Dish).where(Dish.is_active.is_(True)).order_by(Dish.dish_code))
        ).all()

        sales_rows = (
            await session.execute(
                select(OrderItem.dish_code, func.coalesce(func.sum(OrderItem.quantity), 0).label("qty"))
                .join(Order, OrderItem.order_no == Order.order_no)
                .where(Order.store_code == store_code, Order.created_at >= today_start)
                .group_by(OrderItem.dish_code)
            )
        ).all()
        sales_map = {r.dish_code: int(r.qty) for r in sales_rows}

        bom_rows = (await session.scalars(select(DishBOM))).all()
        bom_by_dish: dict[str, list[DishBOM]] = {}
        for b in bom_rows:
            bom_by_dish.setdefault(b.dish_code, []).append(b)

        inv_rows = (
            await session.scalars(select(StoreInventory).where(StoreInventory.store_code == store_code))
        ).all()
        inv_map = {r.ingredient_code: r.current_stock_qty for r in inv_rows}

        categories: list[str] = []
        dish_list = []
        for d in dishes:
            if d.category not in categories:
                categories.append(d.category)
            boms = bom_by_dish.get(d.dish_code, [])
            in_stock = all(inv_map.get(b.ingredient_code, 0.0) >= b.qty_per_serving for b in boms)
            dish_list.append(
                {
                    "dish_code": d.dish_code,
                    "dish_name": d.dish_name,
                    "category": d.category,
                    "price": d.price,
                    "description": d.description,
                    "badge": d.badge,
                    "today_sales_qty": sales_map.get(d.dish_code, 0),
                    "in_stock": in_stock,
                }
            )

        return {
            "store": {
                "store_code": target_store.store_code,
                "store_name": target_store.store_name,
                "table_no": "A12 桌",
                "distance_text": "堂食扫码点餐 · 距您 120m",
            },
            "stores": [{"store_code": s.store_code, "store_name": s.store_name} for s in stores],
            "categories": categories,
            "dishes": dish_list,
        }


@router.get("/member/{member_code}")
async def get_c_client_member(member_code: str = "M001"):
    """Public C-client member preview with AI meal recommendation."""
    factory = get_rw_session_factory()
    async with factory() as session:
        member = await session.scalar(select(Member).where(Member.member_code == member_code))
        if not member:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"会员 {member_code} 不存在")
        return {
            "member_code": member.member_code,
            "name": member.name,
            "tier": member.tier,
            "points": member.points,
            "balance": round(member.balance, 2),
            "coupons_count": member.coupons_count,
            "ai_recommendation": f"根据您的{member.tier[:2]}口味偏好，推荐“招牌鲜切肥牛锅 + 冰摇柚子气泡茶”双人套餐。",
        }


@router.post("/orders", status_code=status.HTTP_201_CREATED)
async def create_c_client_order(req: CreateCClientOrderRequest):
    """Commit C-client order atomically: write order/items, deduct BOM stock, update member & invalidate cache."""
    factory = get_rw_session_factory()
    async with factory() as session:
        async with session.begin():
            store = await session.scalar(select(Store).where(Store.store_code == req.store_code))
            if not store:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"门店 {req.store_code} 不存在")

            dish_codes = [it.dish_code for it in req.items]
            dishes = (await session.scalars(select(Dish).where(Dish.dish_code.in_(dish_codes)))).all()
            dish_map = {d.dish_code: d for d in dishes}
            for it in req.items:
                if it.dish_code not in dish_map:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST, detail=f"菜品 {it.dish_code} 不存在"
                    )

            # Aggregate BOM deductions
            boms = (await session.scalars(select(DishBOM).where(DishBOM.dish_code.in_(dish_codes)))).all()
            ing_needed: dict[str, float] = {}
            for it in req.items:
                for b in boms:
                    if b.dish_code == it.dish_code:
                        ing_needed[b.ingredient_code] = round(
                            ing_needed.get(b.ingredient_code, 0.0) + b.qty_per_serving * it.quantity, 4
                        )

            ing_codes = list(ing_needed.keys())
            ing_objs = (
                await session.scalars(select(Ingredient).where(Ingredient.ingredient_code.in_(ing_codes)))
            ).all()
            ing_meta = {i.ingredient_code: i for i in ing_objs}

            inv_objs = (
                await session.scalars(
                    select(StoreInventory)
                    .where(
                        StoreInventory.store_code == req.store_code,
                        StoreInventory.ingredient_code.in_(ing_codes),
                    )
                    .with_for_update()
                )
            ).all()
            inv_map = {r.ingredient_code: r for r in inv_objs}

            deductions = []
            for ing_code, qty_needed in ing_needed.items():
                inv_row = inv_map.get(ing_code)
                if not inv_row or inv_row.current_stock_qty < qty_needed:
                    ing_name = ing_meta[ing_code].ingredient_name if ing_code in ing_meta else ing_code
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=f"食材 {ing_name} 库存不足，无法下单",
                    )
                inv_row.current_stock_qty = round(inv_row.current_stock_qty - qty_needed, 2)
                deductions.append(
                    {
                        "ingredient_code": ing_code,
                        "ingredient_name": ing_meta[ing_code].ingredient_name if ing_code in ing_meta else ing_code,
                        "deducted_kg": round(qty_needed, 2),
                        "remaining_kg": inv_row.current_stock_qty,
                    }
                )

            order_no = f"ORD-{date.today():%Y%m%d}-{uuid.uuid4().hex[:6].upper()}"
            gross_amount = 0.0
            order_items: list[OrderItem] = []
            for it in req.items:
                d = dish_map[it.dish_code]
                sub = round(d.price * it.quantity, 2)
                gross_amount += sub
                order_items.append(
                    OrderItem(
                        order_no=order_no,
                        dish_code=d.dish_code,
                        dish_name=d.dish_name,
                        category=d.category,
                        quantity=it.quantity,
                        unit_price=d.price,
                        subtotal=sub,
                    )
                )
            gross_amount = round(gross_amount, 2)

            discount_amount = 0.0
            member_obj = None
            if req.member_code:
                member_obj = await session.scalar(
                    select(Member).where(Member.member_code == req.member_code).with_for_update()
                )
                if member_obj and req.use_coupon and member_obj.coupons_count > 0:
                    discount_amount = min(15.0, gross_amount)
                    member_obj.coupons_count -= 1

            paid_amount = round(gross_amount - discount_amount, 2)
            points_earned = int(paid_amount) if member_obj else 0

            if member_obj:
                member_obj.points += points_earned
                member_obj.balance = round(max(0.0, member_obj.balance - paid_amount), 2)
                member_obj.total_spend = round(member_obj.total_spend + paid_amount, 2)
                member_obj.visit_count += 1

            session.add(
                Order(
                    order_no=order_no,
                    store_code=req.store_code,
                    table_no=req.table_no,
                    member_code=member_obj.member_code if member_obj else None,
                    gross_amount=gross_amount,
                    discount_amount=discount_amount,
                    paid_amount=paid_amount,
                    points_earned=points_earned,
                    channel="c_client",
                    created_at=datetime.now(),
                )
            )
            session.add_all(order_items)

        updated_member = None
        if member_obj:
            updated_member = {
                "member_code": member_obj.member_code,
                "name": member_obj.name,
                "tier": member_obj.tier,
                "points": member_obj.points,
                "balance": member_obj.balance,
                "coupons_count": member_obj.coupons_count,
            }

    await invalidate_store_caches(req.store_code)
    return {
        "order_no": order_no,
        "store_code": req.store_code,
        "store_name": store.store_name,
        "gross_amount": gross_amount,
        "discount_amount": discount_amount,
        "paid_amount": paid_amount,
        "points_earned": points_earned,
        "updated_member": updated_member,
        "inventory_deductions": deductions,
        "cache_invalidated": True,
    }
