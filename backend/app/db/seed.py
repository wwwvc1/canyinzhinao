from datetime import date, datetime, timedelta
import random

from sqlalchemy import func, inspect, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.security import DEMO_ACCOUNTS, hash_password
from backend.app.db.models import (
    AuditLog,
    Base,
    Dish,
    DishBOM,
    Ingredient,
    LossRecord,
    Member,
    Order,
    OrderItem,
    Region,
    ReplenishmentRequest,
    Store,
    StoreInventory,
    UserAccount,
)
from backend.app.db.session import get_rw_engine, get_rw_session_factory

STORES_DATA = [
    {
        "store_code": "S001",
        "store_name": "上海静安旗舰店",
        "region_code": "EAST",
        "region_name": "华东大区",
        "city": "上海",
        "address": "上海市静安区南京西路1601号",
        "latitude": 31.2243,
        "longitude": 121.4453,
    },
    {
        "store_code": "S002",
        "store_name": "上海徐汇美罗店",
        "region_code": "EAST",
        "region_name": "华东大区",
        "city": "上海",
        "address": "上海市徐汇区肇嘉浜路1111号",
        "latitude": 31.1930,
        "longitude": 121.4380,
    },
    {
        "store_code": "S003",
        "store_name": "杭州西湖银泰店",
        "region_code": "EAST",
        "region_name": "华东大区",
        "city": "杭州",
        "address": "杭州市上城区延安路98号",
        "latitude": 30.2590,
        "longitude": 120.1650,
    },
    {
        "store_code": "S004",
        "store_name": "南京新街口店",
        "region_code": "EAST",
        "region_name": "华东大区",
        "city": "南京",
        "address": "南京市秦淮区中山南路1号",
        "latitude": 32.0415,
        "longitude": 118.7841,
    },
    {
        "store_code": "S005",
        "store_name": "北京国贸旗舰店",
        "region_code": "NORTH",
        "region_name": "华北大区",
        "city": "北京",
        "address": "北京市朝阳区建国门外大街1号",
        "latitude": 39.9087,
        "longitude": 116.4590,
    },
]

DISHES_DATA = [
    ("D001", "招牌鲜切肥牛锅", "招牌必点", 98.0, "每日冷链鲜切谷饲肥牛，配金汤菌菇锅底", "销量第1"),
    ("D002", "黄金脆皮鸡块", "酥脆小吃", 36.0, "现炸散养鸡腿肉外酥里嫩，佐椒盐梅子酱", "人气热销"),
    ("D003", "冰摇柚子气泡茶", "特调饮品", 22.0, "红心西柚鲜果手摇搭配冷萃四季春茶底", "解腻搭档"),
    ("D004", "澳洲M9雪花牛排锅", "招牌必点", 158.0, "厚切M9级雪花和牛配松露菌菇浓汤", "主厨严选"),
    ("D005", "鲜切吊龙伴嫩牛肉", "鲜切肉类", 68.0, "现点现切黄牛吊龙，8秒涮煮鲜嫩弹牙", "每日现切"),
    ("D006", "手打黑虎虾滑拼盘", "招牌必点", 54.0, "92%整颗黑虎虾仁手打制成，口感Q弹", "Q弹鲜嫩"),
    ("D007", "椒麻酥肉拼炸鲜奶", "酥脆小吃", 32.0, "川味花椒脆酥肉与奶香炸鲜奶双拼", None),
    ("D008", "手切滩羊羔羊肉卷", "鲜切肉类", 72.0, "宁夏盐池滩羊直供，鲜甜无膻味", "冬日暖锅"),
    ("D009", "黑松露菌菇双拼", "招牌必点", 46.0, "高原香菇绣球菌配云南黑松露酱", "素食优选"),
    ("D010", "现熬老坛酸菜毛肚", "鲜切肉类", 64.0, "脆嫩水牛毛肚配三年老坛酸菜锅底", None),
    ("D011", "陈皮老鸭冬瓜煲", "招牌必点", 88.0, "十年新会陈皮文火慢炖麻鸭老汤", None),
    ("D012", "竹蔗马蹄雪梨饮", "特调饮品", 24.0, "鲜榨竹蔗马蹄与雪梨清润生津", "清润解辣"),
]

INGREDIENTS_DATA = [
    ("ING001", "谷饲肥牛", "kg", "肉类主料", 3.0, 74.0),
    ("ING002", "金汤菌菇锅底", "kg", "锅底汤料", 2.0, 24.0),
    ("ING003", "澳洲M9和牛切片", "kg", "肉类主料", 2.5, 165.0),
    ("ING004", "散养鸡腿肉", "kg", "禽肉主料", 3.5, 28.0),
    ("ING005", "黄牛吊龙肉", "kg", "肉类主料", 3.2, 86.0),
    ("ING006", "黑虎虾仁泥", "kg", "海鲜滑类", 3.0, 78.0),
    ("ING007", "猪梅花肉条", "kg", "肉类主料", 3.0, 34.0),
    ("ING008", "红心西柚原浆", "kg", "饮品原料", 2.5, 32.0),
    ("ING009", "宁夏滩羊肉", "kg", "肉类主料", 3.0, 82.0),
    ("ING010", "高原鲜香菇拼盘", "kg", "菌菇蔬菜", 5.5, 22.0),
    ("ING011", "黑松露酱", "kg", "调味辅料", 1.5, 190.0),
    ("ING012", "鲜水牛毛肚", "kg", "鲜货内脏", 4.0, 92.0),
    ("ING013", "脆炸复合裹粉", "kg", "干货辅料", 1.5, 14.0),
    ("ING014", "冷萃四季春茶汤", "L", "饮品原料", 2.0, 12.0),
    ("ING015", "散养麻鸭块", "kg", "禽肉主料", 3.2, 38.0),
    ("ING016", "鲜榨马蹄雪梨汁", "L", "饮品原料", 2.8, 18.0),
]

BOM_DATA = [
    ("D001", "ING001", 0.30),
    ("D001", "ING002", 0.45),
    ("D002", "ING004", 0.25),
    ("D002", "ING013", 0.08),
    ("D003", "ING008", 0.15),
    ("D003", "ING014", 0.25),
    ("D004", "ING003", 0.28),
    ("D004", "ING002", 0.45),
    ("D005", "ING005", 0.22),
    ("D006", "ING006", 0.20),
    ("D007", "ING007", 0.18),
    ("D008", "ING009", 0.25),
    ("D009", "ING010", 0.25),
    ("D009", "ING011", 0.03),
    ("D010", "ING012", 0.20),
    ("D011", "ING015", 0.40),
    ("D012", "ING016", 0.35),
]

MEMBERS_DATA = [
    ("M001", "林先生", "黑金会员", 2480, 360.0, 2, "S001", 8640.0, 18),
    ("M002", "张女士", "黑金会员", 3120, 520.0, 3, "S001", 11200.0, 24),
    ("M003", "陈先生", "黄金会员", 1450, 180.0, 1, "S002", 4280.0, 11),
    ("M004", "王女士", "黄金会员", 980, 120.0, 2, "S003", 3160.0, 9),
    ("M005", "李先生", "普通会员", 420, 0.0, 1, "S004", 1240.0, 4),
    ("M006", "赵女士", "黑金会员", 4080, 880.0, 4, "S005", 14800.0, 31),
]


EXTRA_STAFF_SEED = [
    ("U000", "admin", "13800138000", "Admin@2026", "系统管理员", "平台运维中心 · 系统管理员", "system_admin", "SYSTEM", "SYSTEM"),
    ("U001", "lin_zhiyuan", "13800138001", "DemoPass2026!", "林志远", "上海静安旗舰店 · 店长", "store_manager", "S001", "EAST"),
    ("U002", "zhou_ming", "13800138002", "DemoPass2026!", "周明", "华东大区 · 区域运营经理", "region_manager", "EAST_ALL", "EAST"),
    ("U003", "chen_siyu", "13800138003", "DemoPass2026!", "陈思语", "全国总部 · 经营分析总监", "hq_director", "ALL", "ALL"),
    ("U004", "wu_fang", "13800138004", "DemoPass2026!", "吴芳", "上海徐汇美罗店 · 店长", "store_manager", "S002", "EAST"),
    ("U005", "sun_lei", "13800138005", "DemoPass2026!", "孙磊", "杭州西湖银泰店 · 店长", "store_manager", "S003", "EAST"),
    ("U006", "he_min", "13800138006", "DemoPass2026!", "何敏", "南京新街口店 · 店长", "store_manager", "S004", "EAST"),
    ("U007", "zhao_kai", "13800138007", "DemoPass2026!", "赵凯", "北京国贸旗舰店 · 店长", "store_manager", "S005", "NORTH"),
    ("U008", "li_qiang", "13800138008", "DemoPass2026!", "李强", "华北大区 · 区域运营经理", "region_manager", "NORTH_ALL", "NORTH"),
]

STORE_ASSIGNMENT_DEFAULTS = {
    "S001": ("U001", "U002"),
    "S002": ("U004", "U002"),
    "S003": ("U005", "U002"),
    "S004": ("U006", "U002"),
    "S005": ("U007", "U008"),
}


def _ensure_r7_columns_sync(sync_conn) -> None:
    """Idempotently add Round 7 columns to existing MySQL/SQLite tables without dropping data."""
    insp = inspect(sync_conn)
    dialect = sync_conn.dialect.name
    if insp.has_table("stores"):
        store_cols = {c["name"] for c in insp.get_columns("stores")}
        if "manager_user_id" not in store_cols:
            sync_conn.execute(text("ALTER TABLE stores ADD COLUMN manager_user_id VARCHAR(32) NULL"))
        if "region_manager_user_id" not in store_cols:
            sync_conn.execute(text("ALTER TABLE stores ADD COLUMN region_manager_user_id VARCHAR(32) NULL"))
    if insp.has_table("users"):
        user_cols = {c["name"] for c in insp.get_columns("users")}
        if "phone" not in user_cols:
            sync_conn.execute(text("ALTER TABLE users ADD COLUMN phone VARCHAR(20) NULL"))
        if "is_active" not in user_cols:
            default_expr = "1" if dialect == "sqlite" else "1"
            sync_conn.execute(text(f"ALTER TABLE users ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT {default_expr}"))
        if "created_at" not in user_cols:
            if dialect == "sqlite":
                sync_conn.execute(text("ALTER TABLE users ADD COLUMN created_at DATETIME DEFAULT CURRENT_TIMESTAMP"))
            else:
                sync_conn.execute(text("ALTER TABLE users ADD COLUMN created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP"))


async def _ensure_r7_users_and_assignments(session: AsyncSession) -> None:
    """Idempotently seed all 9 staff accounts (with phones/passwords) and store assignments."""
    for uid, uname, phone, raw_pw, dname, title, role, scode, rcode in EXTRA_STAFF_SEED:
        existing = await session.scalar(select(UserAccount).where(UserAccount.user_id == uid))
        if existing is None:
            session.add(
                UserAccount(
                    user_id=uid,
                    username=uname,
                    phone=phone,
                    password_hash=hash_password(raw_pw),
                    display_name=dname,
                    title=title,
                    role=role,
                    store_code=scode,
                    region_code=rcode,
                    is_active=True,
                )
            )
        else:
            if not existing.phone:
                existing.phone = phone

    for scode, (mgr_uid, rmgr_uid) in STORE_ASSIGNMENT_DEFAULTS.items():
        st = await session.scalar(select(Store).where(Store.store_code == scode))
        if st is not None:
            if not st.manager_user_id:
                st.manager_user_id = mgr_uid
            if not st.region_manager_user_id:
                st.region_manager_user_id = rmgr_uid

    audit_count = await session.scalar(select(func.count()).select_from(AuditLog))
    if not audit_count:
        session.add(
            AuditLog(
                actor_user_id="U000",
                actor_name="系统管理员",
                actor_role="system_admin",
                action="system_bootstrap",
                target_type="system",
                target_id="catering_ops",
                summary="系统初始化完成，已加载 5 家门店、9 名员工账号与零信任策略",
                detail_json={"stores": 5, "users": len(EXTRA_STAFF_SEED)},
            )
        )


async def init_db_and_seed() -> None:
    """Create tables if needed and idempotently seed realistic catering demo data."""
    engine = get_rw_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_ensure_r7_columns_sync)

    factory = get_rw_session_factory()
    async with factory() as session:
        existing_stores = await session.scalar(select(func.count()).select_from(Store))
        if existing_stores and existing_stores >= 5:
            await _ensure_r7_users_and_assignments(session)
            await session.commit()
            return

        await _seed_reference_data(session)
        await _ensure_r7_users_and_assignments(session)
        await _seed_inventory_and_loss(session)
        await _seed_orders_history(session)
        await _seed_replenishment_requests(session)
        await session.commit()


async def _seed_reference_data(session: AsyncSession) -> None:
    for region_code, region_name in [("EAST", "华东大区"), ("NORTH", "华北大区")]:
        if not await session.scalar(select(Region).where(Region.region_code == region_code)):
            session.add(Region(region_code=region_code, region_name=region_name))

    for s in STORES_DATA:
        if not await session.scalar(select(Store).where(Store.store_code == s["store_code"])):
            session.add(Store(**s, status="open"))

    default_pw_hash = hash_password("DemoPass2026!")
    for ctx in DEMO_ACCOUNTS.values():
        if not await session.scalar(select(UserAccount).where(UserAccount.user_id == ctx.user_id)):
            session.add(
                UserAccount(
                    user_id=ctx.user_id,
                    username=ctx.username,
                    password_hash=default_pw_hash,
                    display_name=ctx.display_name,
                    title=ctx.title,
                    role=ctx.role,
                    store_code=ctx.store_code,
                    region_code=ctx.region_code,
                )
            )

    for code, name, cat, price, desc, badge in DISHES_DATA:
        if not await session.scalar(select(Dish).where(Dish.dish_code == code)):
            session.add(
                Dish(
                    dish_code=code,
                    dish_name=name,
                    category=cat,
                    price=price,
                    description=desc,
                    badge=badge,
                    is_active=True,
                )
            )

    for code, name, unit, cat, baseline, cost in INGREDIENTS_DATA:
        if not await session.scalar(select(Ingredient).where(Ingredient.ingredient_code == code)):
            session.add(
                Ingredient(
                    ingredient_code=code,
                    ingredient_name=name,
                    unit=unit,
                    category=cat,
                    baseline_loss_rate_pct=baseline,
                    unit_cost=cost,
                )
            )

    await session.flush()

    for dish_code, ing_code, qty in BOM_DATA:
        exists = await session.scalar(
            select(DishBOM).where(DishBOM.dish_code == dish_code, DishBOM.ingredient_code == ing_code)
        )
        if not exists:
            session.add(DishBOM(dish_code=dish_code, ingredient_code=ing_code, qty_per_serving=qty))

    for m_code, name, tier, pts, bal, coupons, home_store, spend, visits in MEMBERS_DATA:
        if not await session.scalar(select(Member).where(Member.member_code == m_code)):
            session.add(
                Member(
                    member_code=m_code,
                    name=name,
                    tier=tier,
                    points=pts,
                    balance=bal,
                    coupons_count=coupons,
                    home_store_code=home_store,
                    total_spend=spend,
                    visit_count=visits,
                )
            )
    await session.flush()


async def _seed_inventory_and_loss(session: AsyncSession) -> None:
    today = date.today()
    rng = random.Random(42)

    # 1. Store Inventory for all 5 stores x 16 ingredients
    for store in STORES_DATA:
        s_code = store["store_code"]
        for ing_code, _, _, _, _, _ in INGREDIENTS_DATA:
            exists = await session.scalar(
                select(StoreInventory).where(
                    StoreInventory.store_code == s_code, StoreInventory.ingredient_code == ing_code
                )
            )
            if exists:
                continue

            safety = 18.0 if s_code in ("S003", "S004") else 20.0
            surplus = 35.0
            stock = round(rng.uniform(28.0, 56.0), 1)
            expiry = today + timedelta(days=rng.randint(5, 18))

            # Storyline pins:
            # S001 谷饲肥牛 low stock (8.5kg < safety 20kg)
            if s_code == "S001" and ing_code == "ING001":
                stock = 8.5
                safety = 20.0
                surplus = 45.0
                expiry = today + timedelta(days=2)
            # S002 谷饲肥牛 surplus (68.0kg, distance 4.2km from S001)
            elif s_code == "S002" and ing_code == "ING001":
                stock = 68.0
                safety = 20.0
                surplus = 35.0
                expiry = today + timedelta(days=9)
            elif s_code == "S003" and ing_code == "ING001":
                stock = 52.0
                safety = 18.0
                surplus = 32.0
            elif s_code == "S004" and ing_code == "ING001":
                stock = 44.0
                safety = 18.0
                surplus = 30.0
            elif s_code == "S005" and ing_code == "ING001":
                stock = 61.0
                safety = 22.0
                surplus = 38.0
            # Additional realistic alerts for dashboard alert_count = 3
            elif s_code == "S001" and ing_code == "ING012":
                stock = 6.2
                safety = 12.0
                expiry = today + timedelta(days=1)
            elif s_code == "S003" and ing_code == "ING010":
                stock = 7.4
                safety = 14.0
                expiry = today + timedelta(days=2)

            session.add(
                StoreInventory(
                    store_code=s_code,
                    ingredient_code=ing_code,
                    current_stock_qty=stock,
                    safety_stock_qty=safety,
                    surplus_threshold_qty=surplus,
                    nearest_expiry_date=expiry,
                )
            )

    # 2. 30-day Loss Records for key ingredients across stores
    tracked_ings = [
        ("ING001", "谷饲肥牛", 3.0),
        ("ING004", "散养鸡腿肉", 3.5),
        ("ING008", "红心西柚原浆", 2.5),
        ("ING010", "高原鲜香菇拼盘", 5.5),
        ("ING012", "鲜水牛毛肚", 4.0),
    ]
    for day_offset in range(29, -1, -1):
        rec_date = today - timedelta(days=day_offset)
        for store in STORES_DATA:
            s_code = store["store_code"]
            for ing_code, _, baseline in tracked_ings:
                exists = await session.scalar(
                    select(LossRecord).where(
                        LossRecord.store_code == s_code,
                        LossRecord.ingredient_code == ing_code,
                        LossRecord.record_date == rec_date,
                    )
                )
                if exists:
                    continue

                # Scenario: S001 谷饲肥牛 recent 3 days (day_offset in 0, 1, 2) -> 8.6% loss rate, excess 11.2kg total
                if s_code == "S001" and ing_code == "ING001" and day_offset in (0, 1, 2):
                    theo = 66.67
                    if day_offset == 2:
                        rate = 8.4
                        loss_qty = 5.60
                        cause_cat = "冷链温控波动"
                        detail = "2号冷柜夜间除霜温度波动(+4.2°C)导致表层渗水报损"
                    elif day_offset == 1:
                        rate = 8.8
                        loss_qty = 5.87
                        cause_cat = "切配损耗偏高"
                        detail = "晚高峰手工切配边角料与解冻血水损耗偏高"
                    else:
                        rate = 8.6
                        loss_qty = 5.73
                        cause_cat = "冷链温控波动"
                        detail = "冷链回温波动叠加切配修边损耗（近3日均损耗率 8.6%，超基准 3.0%）"
                    actual = round(theo + loss_qty, 2)
                    severity = "high"
                elif s_code == "S001" and ing_code == "ING012" and day_offset in (0, 1):
                    theo = 18.0
                    rate = 7.8
                    loss_qty = round(theo * (rate / 100.0), 2)
                    actual = round(theo + loss_qty, 2)
                    cause_cat = "效期报废"
                    detail = "鲜毛肚临期水发损耗偏高"
                    severity = "medium"
                elif s_code == "S003" and ing_code == "ING010" and day_offset in (0, 1):
                    theo = 24.0
                    rate = 9.2
                    loss_qty = round(theo * (rate / 100.0), 2)
                    actual = round(theo + loss_qty, 2)
                    cause_cat = "盘点差异"
                    detail = "菌菇类潮湿存储导致呼吸失重与拣选报损"
                    severity = "medium"
                else:
                    theo = round(rng.uniform(18.0, 45.0), 2)
                    rate = round(max(1.2, baseline + rng.uniform(-0.8, 1.1)), 2)
                    loss_qty = round(theo * (rate / 100.0), 2)
                    actual = round(theo + loss_qty, 2)
                    cause_cat = "正常损耗"
                    detail = "日常标准加工及合理自然损耗"
                    severity = "normal"

                session.add(
                    LossRecord(
                        store_code=s_code,
                        ingredient_code=ing_code,
                        record_date=rec_date,
                        theoretical_usage_qty=theo,
                        actual_usage_qty=actual,
                        loss_qty=loss_qty,
                        loss_rate_pct=rate,
                        cause_category=cause_cat,
                        cause_detail=detail,
                        severity=severity,
                    )
                )


async def _seed_orders_history(session: AsyncSession) -> None:
    today = date.today()
    rng = random.Random(20261212)
    dish_map = {d[0]: d for d in DISHES_DATA}
    dish_codes = [d[0] for d in DISHES_DATA]
    member_codes = [m[0] for m in MEMBERS_DATA] + [None, None]

    # Store scale factors for realistic multi-store spread
    store_daily_orders = {
        "S001": (165, 220),
        "S002": (140, 195),
        "S003": (125, 175),
        "S004": (110, 160),
        "S005": (175, 235),
    }

    seq = 1
    for day_offset in range(29, -1, -1):
        ord_date = today - timedelta(days=day_offset)
        date_tag = ord_date.strftime("%Y%m%d")

        for store in STORES_DATA:
            s_code = store["store_code"]
            if day_offset == 0 and s_code == "S001":
                # Deterministic today baseline for S001: 218 orders, D001 = 86 servings
                await _seed_s001_today_orders(session, ord_date, date_tag, dish_map, rng)
                continue

            low, high = store_daily_orders[s_code]
            # Keep 30-day volume fast to seed (40-60 orders per day per store, weighted to realistic ticket)
            # Wait: for today (day_offset == 0) across other stores use 45-65 orders, historical 28-40 orders
            num_orders = rng.randint(45, 65) if day_offset == 0 else rng.randint(24, 38)
            for idx in range(num_orders):
                order_no = f"ORD-{date_tag}-{s_code}-{seq:05d}"
                seq += 1
                hour = rng.choice([11, 12, 13, 17, 18, 19, 20, 21])
                minute = rng.randint(0, 59)
                created_dt = datetime(ord_date.year, ord_date.month, ord_date.day, hour, minute, rng.randint(0, 59))
                m_code = rng.choice(member_codes)
                chosen = rng.sample(dish_codes, k=rng.randint(2, 4))

                gross = 0.0
                items: list[OrderItem] = []
                for dc in chosen:
                    _, d_name, d_cat, d_price, _, _ = dish_map[dc]
                    qty = rng.randint(1, 2)
                    sub = round(d_price * qty, 2)
                    gross += sub
                    items.append(
                        OrderItem(
                            order_no=order_no,
                            dish_code=dc,
                            dish_name=d_name,
                            category=d_cat,
                            quantity=qty,
                            unit_price=d_price,
                            subtotal=sub,
                        )
                    )
                discount = 15.0 if (m_code and gross >= 150) else 0.0
                paid = round(gross - discount, 2)
                session.add(
                    Order(
                        order_no=order_no,
                        store_code=s_code,
                        table_no=f"A{rng.randint(1, 28):02d}",
                        member_code=m_code,
                        gross_amount=round(gross, 2),
                        discount_amount=discount,
                        paid_amount=paid,
                        points_earned=int(paid) if m_code else 0,
                        channel="dine_in",
                        created_at=created_dt,
                    )
                )
                session.add_all(items)


async def _seed_s001_today_orders(
    session: AsyncSession,
    ord_date: date,
    date_tag: str,
    dish_map: dict[str, tuple],
    rng: random.Random,
) -> None:
    """Seed S001 today orders with exact D001=86 servings and ~¥28,640 revenue across 218 orders."""
    member_codes = [m[0] for m in MEMBERS_DATA] + [None]
    # Distribute 86 servings of D001 across the first 78 orders (some qty=2, mostly qty=1)
    d001_quantities = [2] * 8 + [1] * 70  # sum = 16 + 70 = 86
    other_dishes = [d[0] for d in DISHES_DATA if d[0] != "D001"]

    for i in range(218):
        order_no = f"ORD-{date_tag}-S001-TODAY-{i+1:04d}"
        hour = rng.choice([11, 12, 13, 17, 18, 19, 20, 21])
        created_dt = datetime(ord_date.year, ord_date.month, ord_date.day, hour, rng.randint(0, 59), rng.randint(0, 59))
        m_code = member_codes[i % len(member_codes)]
        items: list[OrderItem] = []
        gross = 0.0

        if i < len(d001_quantities):
            qty_d001 = d001_quantities[i]
            _, d_name, d_cat, d_price, _, _ = dish_map["D001"]
            sub = round(d_price * qty_d001, 2)
            gross += sub
            items.append(
                OrderItem(
                    order_no=order_no,
                    dish_code="D001",
                    dish_name=d_name,
                    category=d_cat,
                    quantity=qty_d001,
                    unit_price=d_price,
                    subtotal=sub,
                )
            )
            extra = rng.choice(["D002", "D003", "D012"])
            _, e_name, e_cat, e_price, _, _ = dish_map[extra]
            gross += e_price
            items.append(
                OrderItem(
                    order_no=order_no,
                    dish_code=extra,
                    dish_name=e_name,
                    category=e_cat,
                    quantity=1,
                    unit_price=e_price,
                    subtotal=e_price,
                )
            )
        else:
            chosen = rng.sample(other_dishes, k=2)
            for dc in chosen:
                _, d_name, d_cat, d_price, _, _ = dish_map[dc]
                sub = round(d_price, 2)
                gross += sub
                items.append(
                    OrderItem(
                        order_no=order_no,
                        dish_code=dc,
                        dish_name=d_name,
                        category=d_cat,
                        quantity=1,
                        unit_price=d_price,
                        subtotal=sub,
                    )
                )

        discount = 10.0 if (m_code and gross >= 130) else 0.0
        paid = round(gross - discount, 2)
        session.add(
            Order(
                order_no=order_no,
                store_code="S001",
                table_no=f"A{(i % 24) + 1:02d}",
                member_code=m_code,
                gross_amount=round(gross, 2),
                discount_amount=discount,
                paid_amount=paid,
                points_earned=int(paid) if m_code else 0,
                channel="dine_in",
                created_at=created_dt,
            )
        )
        session.add_all(items)


async def _seed_replenishment_requests(session: AsyncSession) -> None:
    existing = await session.scalar(select(func.count()).select_from(ReplenishmentRequest))
    if existing and existing > 0:
        return

    session.add_all(
        [
            ReplenishmentRequest(
                request_no="REP-20261210-001",
                source_store_code="S002",
                source_store_name="上海徐汇美罗店",
                target_store_code="S001",
                target_store_name="上海静安旗舰店",
                ingredient_code="ING002",
                ingredient_name="金汤菌菇锅底",
                quantity=18.0,
                unit="kg",
                reason="周末午晚高峰锅底备货偏紧，申请同城紧急调拨",
                status="approved",
                created_by="林志远",
                approved_by="周明",
                approval_comment="同意同城冷链配送调拨",
            ),
            ReplenishmentRequest(
                request_no="REP-20261211-002",
                source_store_code="S004",
                source_store_name="南京新街口店",
                target_store_code="S003",
                target_store_name="杭州西湖银泰店",
                ingredient_code="ING010",
                ingredient_name="高原鲜香菇拼盘",
                quantity=15.0,
                unit="kg",
                reason="高原香菇临期拣选损耗偏高，当前库存低于安全水位",
                status="pending",
                created_by="杭州值班经理",
                approved_by=None,
                approval_comment=None,
            ),
        ]
    )
