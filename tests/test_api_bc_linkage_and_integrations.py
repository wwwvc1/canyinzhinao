"""Auth & RBAC, dashboards, alerts/replenishment approval, B/C real-time linkage & IM adapters."""

from __future__ import annotations

import base64
import hashlib
import hmac
import time

import pytest
from sqlalchemy import select

from conftest import login_headers


@pytest.fixture
def fake_capabilities(fresh_env, monkeypatch):
    """Serve auth:// capabilities in-process (no live MCP network) using real MCP role policy."""
    from sqlalchemy import select as sa_select

    from backend.app.db.models import Store
    from mcp_server.auth import MCPUserContext, build_capabilities_dict

    async def fake_fetch_mcp_capabilities(user_ctx):
        mctx = MCPUserContext(**user_ctx.model_dump())
        async with fresh_env.factory() as session:
            stmt = sa_select(Store).order_by(Store.store_code)
            if user_ctx.role == "store_manager":
                stmt = stmt.where(Store.store_code == user_ctx.store_code)
            elif user_ctx.role == "region_manager":
                stmt = stmt.where(Store.region_code == user_ctx.region_code)
            stores = (await session.scalars(stmt)).all()
        visible_stores = [
            {"store_code": s.store_code, "store_name": s.store_name, "region_code": s.region_code}
            for s in stores
        ]
        return build_capabilities_dict(mctx, visible_stores)

    import backend.app.api.auth as auth_api

    monkeypatch.setattr(auth_api, "fetch_mcp_capabilities", fake_fetch_mcp_capabilities)


async def test_demo_login_and_me_visible_blocked_tools(api, fake_capabilities):
    expected = {
        "store_manager": {"visible": 8, "blocked": 3, "stores": 1, "store": "S001"},
        "region_manager": {"visible": 10, "blocked": 1, "stores": 4, "store": "EAST_ALL"},
        "hq_director": {"visible": 11, "blocked": 0, "stores": 5, "store": "ALL"},
    }

    for role, exp in expected.items():
        login = await api.post("/api/v1/auth/demo-login", json={"role": role})
        assert login.status_code == 200
        body = login.json()
        assert body["token_type"] == "bearer"
        assert body["user"]["role"] == role
        assert body["user"]["store_code"] == exp["store"]

        headers = {"Authorization": f"Bearer {body['access_token']}"}
        me = await api.get("/api/v1/auth/me", headers=headers)
        assert me.status_code == 200
        data = me.json()
        assert data["user"]["role"] == role
        caps = data["mcp_capabilities"]
        assert caps["injected_context"]["role"] == role
        assert len(caps["visible_tools"]) == exp["visible"]
        assert len(caps["blocked_tools"]) == exp["blocked"]
        assert len(caps["visible_stores"]) == exp["stores"]

    # unauthorized access is rejected
    unauth = await api.get("/api/v1/auth/me")
    assert unauth.status_code == 401


async def test_dashboard_overview_role_scoping(api):
    cases = {
        "store_manager": {"stores": 1, "codes": ["S001"]},
        "region_manager": {"stores": 4, "codes": ["S001", "S002", "S003", "S004"]},
        "hq_director": {"stores": 5, "codes": ["S001", "S002", "S003", "S004", "S005"]},
    }
    for role, exp in cases.items():
        headers = await login_headers(api, role)
        resp = await api.get("/api/v1/dashboard/overview?days=7", headers=headers)
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["scope"]["role"] == role
        assert data["scope"]["store_codes"] == exp["codes"]
        assert "cached" in data["cache_meta"]
        assert set(data["kpis"]) >= {
            "today_revenue",
            "today_orders",
            "avg_ticket",
            "avg_loss_rate_pct",
            "alert_count",
            "member_revenue_share_pct",
        }
        assert isinstance(data["revenue_trend"], list)
        assert isinstance(data["top_dishes"], list)
        assert len(data["store_comparison"]) == exp["stores"]
        assert all("store_name" in s for s in data["store_comparison"])


async def test_alerts_loss_and_replenishment_lists(api):
    headers = await login_headers(api, "store_manager")

    alerts = await api.get("/api/v1/alerts/loss", headers=headers)
    assert alerts.status_code == 200
    items = alerts.json()["items"]
    assert items
    ing001 = next(i for i in items if i["ingredient_code"] == "ING001")
    assert ing001["store_code"] == "S001"
    assert ing001["actual_loss_rate_pct"] == pytest.approx(8.6, abs=0.11)
    assert ing001["baseline_loss_rate_pct"] == pytest.approx(3.0, abs=0.01)
    assert ing001["current_stock_kg"] == pytest.approx(8.5)
    assert ing001["severity"] == "high"
    assert ing001["recommended_prompt"]

    requests = await api.get("/api/v1/replenishment/requests", headers=headers)
    assert requests.status_code == 200
    request_nos = {r["request_no"] for r in requests.json()["items"]}
    assert "REP-20261210-001" in request_nos

    # region_manager sees its whole region, hq_director sees everything
    region_headers = await login_headers(api, "region_manager")
    region_alerts = await api.get("/api/v1/alerts/loss", headers=region_headers)
    assert region_alerts.status_code == 200
    assert all(i["store_code"] in {"S001", "S002", "S003", "S004"} for i in region_alerts.json()["items"])

    hq_headers = await login_headers(api, "hq_director")
    hq_requests = await api.get("/api/v1/replenishment/requests", headers=hq_headers)
    assert hq_requests.status_code == 200


async def test_replenishment_decision_rbac_and_inventory_transfer(fresh_env, api):
    from backend.app.db.models import StoreInventory

    request_no = "REP-20261211-002"  # S004 -> S003, ING010, 15kg, pending
    region_headers = await login_headers(api, "region_manager")
    listing = await api.get("/api/v1/replenishment/requests", headers=region_headers)
    target = next(r for r in listing.json()["items"] if r["request_no"] == request_no)
    request_id = target["id"]
    assert target["status"] == "pending"

    async with fresh_env.factory() as db:
        src_before = await db.scalar(
            select(StoreInventory).where(
                StoreInventory.store_code == "S004", StoreInventory.ingredient_code == "ING010"
            )
        )
        tgt_before = await db.scalar(
            select(StoreInventory).where(
                StoreInventory.store_code == "S003", StoreInventory.ingredient_code == "ING010"
            )
        )
        src_qty = src_before.current_stock_qty
        tgt_qty = tgt_before.current_stock_qty

    # store_manager is forbidden
    store_headers = await login_headers(api, "store_manager")
    forbidden = await api.post(
        f"/api/v1/replenishment/requests/{request_id}/decision",
        headers=store_headers,
        json={"decision": "approved", "comment": "我想自己批"},
    )
    assert forbidden.status_code == 403

    approved = await api.post(
        f"/api/v1/replenishment/requests/{request_id}/decision",
        headers=region_headers,
        json={"decision": "approved", "comment": "同意调拨"},
    )
    assert approved.status_code == 200
    approved_body = approved.json()
    assert approved_body["status"] == "approved"
    assert approved_body["approved_by"] == "周明"

    async with fresh_env.factory() as db:
        src_after = await db.scalar(
            select(StoreInventory).where(
                StoreInventory.store_code == "S004", StoreInventory.ingredient_code == "ING010"
            )
        )
        tgt_after = await db.scalar(
            select(StoreInventory).where(
                StoreInventory.store_code == "S003", StoreInventory.ingredient_code == "ING010"
            )
        )
    assert src_after.current_stock_qty == pytest.approx(round(src_qty - 15.0, 2))
    assert tgt_after.current_stock_qty == pytest.approx(round(tgt_qty + 15.0, 2))


async def test_c_client_menu_member_and_order_linkage(fresh_env, api):
    from backend.app.db.models import StoreInventory

    menu = await api.get("/api/v1/c-client/menu?store_code=S001")
    assert menu.status_code == 200
    menu_body = menu.json()
    assert menu_body["store"]["store_code"] == "S001"
    d001 = next(d for d in menu_body["dishes"] if d["dish_code"] == "D001")
    assert d001["today_sales_qty"] == 86
    assert d001["in_stock"] is True

    member = await api.get("/api/v1/c-client/member/M001")
    assert member.status_code == 200
    member_body = member.json()
    assert member_body["points"] == 2480
    assert member_body["balance"] == pytest.approx(360.0)
    assert member_body["coupons_count"] == 2
    assert member_body["ai_recommendation"]

    order = await api.post(
        "/api/v1/c-client/orders",
        json={
            "store_code": "S001",
            "table_no": "A12",
            "member_code": "M001",
            "use_coupon": True,
            "items": [
                {"dish_code": "D001", "quantity": 2},
                {"dish_code": "D003", "quantity": 1},
            ],
        },
    )
    assert order.status_code == 201, order.text
    order_body = order.json()
    assert order_body["order_no"].startswith("ORD-")
    assert order_body["gross_amount"] == pytest.approx(218.0)
    assert order_body["discount_amount"] == pytest.approx(15.0)
    assert order_body["paid_amount"] == pytest.approx(203.0)
    assert order_body["points_earned"] == 203
    assert order_body["cache_invalidated"] is True

    updated = order_body["updated_member"]
    assert updated["points"] == 2683
    assert updated["balance"] == pytest.approx(157.0)
    assert updated["coupons_count"] == 1

    ing001 = next(d for d in order_body["inventory_deductions"] if d["ingredient_code"] == "ING001")
    assert ing001["deducted_kg"] == pytest.approx(0.6)
    assert ing001["remaining_kg"] == pytest.approx(7.9)

    async with fresh_env.factory() as db:
        inv = await db.scalar(
            select(StoreInventory).where(
                StoreInventory.store_code == "S001", StoreInventory.ingredient_code == "ING001"
            )
        )
    assert inv.current_stock_qty == pytest.approx(7.9)

    # B-side live linkage: today sales of D001 immediately reflects +2
    menu_after = await api.get("/api/v1/c-client/menu?store_code=S001")
    d001_after = next(d for d in menu_after.json()["dishes"] if d["dish_code"] == "D001")
    assert d001_after["today_sales_qty"] == 88


async def test_integrations_status_and_dingtalk_signature(api, simple_agent, monkeypatch):
    from backend.app.core.config import get_settings

    status = await api.get("/api/v1/integrations/status")
    assert status.status_code == 200
    status_body = status.json()
    assert "dingtalk" in status_body and "feishu" in status_body
    assert status_body["dingtalk"]["webhook_endpoint"] == "/api/v1/integrations/dingtalk/webhook"
    assert status_body["feishu"]["webhook_endpoint"] == "/api/v1/integrations/feishu/events"

    secret = "test-dingtalk-app-secret-000"
    monkeypatch.setattr(get_settings(), "DINGTALK_APP_SECRET", secret)

    # wrong signature -> 403
    bad = await api.post(
        "/api/v1/integrations/dingtalk/webhook",
        json={"text": {"content": "查询今天上海静安旗舰店营业额"}},
        headers={"timestamp": str(int(time.time() * 1000)), "sign": "not-a-valid-sign"},
    )
    assert bad.status_code == 403

    timestamp = str(int(time.time() * 1000))
    string_to_sign = f"{timestamp}\n{secret}"
    sign = base64.b64encode(
        hmac.new(secret.encode("utf-8"), string_to_sign.encode("utf-8"), hashlib.sha256).digest()
    ).decode("utf-8")

    good = await api.post(
        "/api/v1/integrations/dingtalk/webhook",
        json={"text": {"content": "查询今天上海静安旗舰店经营概况"}},
        headers={"timestamp": timestamp, "sign": sign},
    )
    assert good.status_code == 200, good.text
    good_body = good.json()
    assert good_body["msgtype"] == "actionCard"
    assert "actionCard" in good_body
    assert good_body["actionCard"]["title"]


async def test_feishu_url_verification_and_mock_im_cards(api, simple_agent):
    challenge = await api.post(
        "/api/v1/integrations/feishu/events",
        json={"type": "url_verification", "challenge": "challenge-token-xyz"},
    )
    assert challenge.status_code == 200
    assert challenge.json() == {"challenge": "challenge-token-xyz"}

    headers = await login_headers(api, "region_manager")

    dingtalk = await api.post(
        "/api/v1/integrations/mock-im/send",
        headers=headers,
        json={"channel": "dingtalk", "message": "查询华东大区今日经营概况"},
    )
    assert dingtalk.status_code == 200
    ding_body = dingtalk.json()
    assert ding_body["msgtype"] == "actionCard"
    assert ding_body["meta"]["channel"] == "dingtalk"
    assert "actionCard" in ding_body

    feishu = await api.post(
        "/api/v1/integrations/mock-im/send",
        headers=headers,
        json={"channel": "feishu", "message": "查询华东大区今日经营概况"},
    )
    assert feishu.status_code == 200
    feishu_body = feishu.json()
    assert feishu_body["msg_type"] == "interactive"
    assert feishu_body["meta"]["channel"] == "feishu"
    assert feishu_body["card"]["header"]["title"]["content"]
    assert any(el["tag"] == "markdown" for el in feishu_body["card"]["elements"])
