"""Automated tests for Round 7 Worktree 2:
1. Director organization management (/api/v1/org/*): RBAC, store expansion, manager handover,
   staff promotion, and manager-to-manager store reassignment.
2. System administrator ops monitor (/api/v1/admin/*): RBAC, async health probes, audit logs,
   user list (no password_hash), account enable/disable (self-protection), and cache refresh.
"""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from backend.app.api import auth, org_admin, sys_monitor
from backend.app.core.security import DEMO_ACCOUNTS, create_access_token
from backend.app.db.models import (
    AuditLog,
    Ingredient,
    Region,
    Store,
    StoreInventory,
    UserAccount,
)


def _auth_header(role: str) -> dict[str, str]:
    token = create_access_token(DEMO_ACCOUNTS[role])
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def org_client(fresh_env):
    test_app = FastAPI()
    test_app.include_router(auth.router)
    test_app.include_router(org_admin.router)
    test_app.include_router(sys_monitor.router)

    transport = httpx.ASGITransport(app=test_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


# ---------------------------------------------------------------------------
# 1. Strict RBAC Matrix
# ---------------------------------------------------------------------------
async def test_org_endpoints_strict_rbac(org_client: httpx.AsyncClient):
    for forbidden_role in ("store_manager", "region_manager", "system_admin"):
        headers = _auth_header(forbidden_role)

        r_overview = await org_client.get("/api/v1/org/overview", headers=headers)
        assert r_overview.status_code == 403, f"{forbidden_role} must be blocked on /org/overview"

        r_create = await org_client.post(
            "/api/v1/org/stores",
            headers=headers,
            json={
                "store_code": "S099",
                "store_name": "越权测试店",
                "region_code": "SOUTH",
                "region_name": "华南大区",
                "city": "深圳",
                "address": "测试路1号",
                "latitude": 22.5,
                "longitude": 113.9,
            },
        )
        assert r_create.status_code == 403

        r_assign = await org_client.post(
            "/api/v1/org/stores/S001/assign-manager",
            headers=headers,
            json={"manager_user_id": "U004"},
        )
        assert r_assign.status_code == 403

        r_promote = await org_client.post(
            "/api/v1/org/staff/U005/promote",
            headers=headers,
            json={"target_role": "region_manager", "region_code": "EAST"},
        )
        assert r_promote.status_code == 403

        r_transfer = await org_client.post(
            "/api/v1/org/managers/transfer-stores",
            headers=headers,
            json={
                "from_manager_user_id": "U002",
                "to_manager_user_id": "U008",
                "store_codes": ["S003"],
            },
        )
        assert r_transfer.status_code == 403

    # Unauthenticated request must return 401
    r_unauth = await org_client.get("/api/v1/org/overview")
    assert r_unauth.status_code == 401


async def test_admin_endpoints_strict_rbac(org_client: httpx.AsyncClient):
    for forbidden_role in ("store_manager", "region_manager", "hq_director"):
        headers = _auth_header(forbidden_role)

        assert (await org_client.get("/api/v1/admin/health", headers=headers)).status_code == 403
        assert (await org_client.get("/api/v1/admin/audit-logs", headers=headers)).status_code == 403
        assert (await org_client.get("/api/v1/admin/users", headers=headers)).status_code == 403
        assert (
            await org_client.post("/api/v1/admin/users/U001/toggle-active", headers=headers)
        ).status_code == 403
        assert (await org_client.post("/api/v1/admin/cache/refresh", headers=headers)).status_code == 403


# ---------------------------------------------------------------------------
# 2. Director Org Management Full DB Flow
# ---------------------------------------------------------------------------
async def test_director_org_overview_and_store_expansion(org_client: httpx.AsyncClient, fresh_env):
    hq_headers = _auth_header("hq_director")

    # Initial overview
    res = await org_client.get("/api/v1/org/overview", headers=hq_headers)
    assert res.status_code == 200
    body = res.json()
    assert len(body["regions"]) == 2
    assert len(body["stores"]) == 5
    assert len(body["staff"]) == 9

    u002 = next(u for u in body["staff"] if u["user_id"] == "U002")
    assert u002["managed_store_codes"] == ["S001", "S002", "S003", "S004"]
    u001 = next(u for u in body["staff"] if u["user_id"] == "U001")
    assert u001["managed_store_codes"] == ["S001"]

    # Create new store in a brand-new region (SOUTH), assigning U004 as manager & U002 as region_manager
    create_resp = await org_client.post(
        "/api/v1/org/stores",
        headers=hq_headers,
        json={
            "store_code": "S006",
            "store_name": "深圳南山万象城店",
            "region_code": "SOUTH",
            "region_name": "华南大区",
            "city": "深圳",
            "address": "深圳市南山区深南大道9668号",
            "latitude": 22.5176,
            "longitude": 113.9430,
            "manager_user_id": "U004",
            "region_manager_user_id": "U002",
        },
    )
    assert create_resp.status_code == 200, create_resp.text
    created = create_resp.json()
    assert created["store_code"] == "S006"
    assert created["region_code"] == "SOUTH"
    assert created["manager_user_id"] == "U004"
    assert created["manager_name"] == "吴芳"

    # Duplicate store_code rejected with 409
    dup_resp = await org_client.post(
        "/api/v1/org/stores",
        headers=hq_headers,
        json={
            "store_code": "S006",
            "store_name": "重复门店",
            "region_code": "SOUTH",
            "region_name": "华南大区",
            "city": "深圳",
            "address": "重复路1号",
            "latitude": 22.5,
            "longitude": 113.9,
        },
    )
    assert dup_resp.status_code == 409

    # Verify DB state: Region created, StoreInventory initialized for all ingredients, U004 updated, AuditLog written
    async with fresh_env.factory() as session:
        south_region = await session.scalar(select(Region).where(Region.region_code == "SOUTH"))
        assert south_region is not None
        assert south_region.region_name == "华南大区"

        ing_count = len((await session.scalars(select(Ingredient))).all())
        inv_rows = (
            await session.scalars(select(StoreInventory).where(StoreInventory.store_code == "S006"))
        ).all()
        assert len(inv_rows) == ing_count
        assert ing_count > 0

        u004 = await session.scalar(select(UserAccount).where(UserAccount.user_id == "U004"))
        assert u004.store_code == "S006"
        assert u004.region_code == "SOUTH"
        assert "深圳南山万象城店" in u004.title

        # Previous store S002 manager_user_id should be cleared since U004 moved to S006
        s002 = await session.scalar(select(Store).where(Store.store_code == "S002"))
        assert s002.manager_user_id is None

        audit = await session.scalar(
            select(AuditLog).where(AuditLog.action == "store_create", AuditLog.target_id == "S006")
        )
        assert audit is not None
        assert audit.actor_user_id == "U003"


async def test_director_store_handover_promote_and_transfer_stores(
    org_client: httpx.AsyncClient, fresh_env
):
    hq_headers = _auth_header("hq_director")

    # Add a trainee manager (simulating newly registered store_manager with UNASSIGNED)
    async with fresh_env.factory() as session:
        session.add(
            UserAccount(
                user_id="U009",
                username="trainee_lin",
                phone="13900139009",
                password_hash="hashed_pw",
                display_name="陈新宇",
                title="待分配门店 · 见习店长",
                role="store_manager",
                store_code="UNASSIGNED",
                region_code="EAST",
                is_active=True,
            )
        )
        await session.commit()

    # 1. Handover S001 from U001 (林志远) to U009 (陈新宇)
    handover_resp = await org_client.post(
        "/api/v1/org/stores/S001/assign-manager",
        headers=hq_headers,
        json={"manager_user_id": "U009", "note": "见习店长转正接管旗舰店"},
    )
    assert handover_resp.status_code == 200, handover_resp.text
    assert handover_resp.json()["manager_user_id"] == "U009"
    assert handover_resp.json()["manager_name"] == "陈新宇"

    async with fresh_env.factory() as session:
        s001 = await session.scalar(select(Store).where(Store.store_code == "S001"))
        assert s001.manager_user_id == "U009"
        u009 = await session.scalar(select(UserAccount).where(UserAccount.user_id == "U009"))
        assert u009.store_code == "S001"
        assert u009.title == "上海静安旗舰店 · 店长"
        u001 = await session.scalar(select(UserAccount).where(UserAccount.user_id == "U001"))
        assert u001.store_code == "UNASSIGNED"
        assert u001.title == "待分配门店 · 店长"
        audit_handover = await session.scalar(
            select(AuditLog).where(
                AuditLog.action == "store_transfer_manager", AuditLog.target_id == "S001"
            )
        )
        assert audit_handover is not None

    # 2. Promote store manager U005 (孙磊, S003) -> region_manager in EAST, assigning S003
    promote_resp = await org_client.post(
        "/api/v1/org/staff/U005/promote",
        headers=hq_headers,
        json={
            "target_role": "region_manager",
            "region_code": "EAST",
            "assign_store_codes": ["S003"],
        },
    )
    assert promote_resp.status_code == 200, promote_resp.text
    p_body = promote_resp.json()
    assert p_body["role"] == "region_manager"
    assert p_body["store_code"] == "EAST_ALL"
    assert p_body["managed_store_codes"] == ["S003"]

    async with fresh_env.factory() as session:
        s003 = await session.scalar(select(Store).where(Store.store_code == "S003"))
        # Single-store manager slot cleared upon promotion
        assert s003.manager_user_id is None
        assert s003.region_manager_user_id == "U005"
        audit_promote = await session.scalar(
            select(AuditLog).where(AuditLog.action == "user_promote", AuditLog.target_id == "U005")
        )
        assert audit_promote is not None

    # 3. Transfer S004 from U002 (周明) to newly promoted region_manager U005 (孙磊)
    # First verify ownership check rejects transferring S005 (belongs to U008) from U002
    bad_transfer = await org_client.post(
        "/api/v1/org/managers/transfer-stores",
        headers=hq_headers,
        json={
            "from_manager_user_id": "U002",
            "to_manager_user_id": "U005",
            "store_codes": ["S005"],
        },
    )
    assert bad_transfer.status_code == 400

    # Valid transfer of S004 from U002 -> U005
    # Also seed a stale cache key to verify cache invalidation runs
    await fresh_env.redis.setex("agg:overview:region_manager:EAST:EAST_ALL:7d", 300, '{"stale":true}')
    transfer_resp = await org_client.post(
        "/api/v1/org/managers/transfer-stores",
        headers=hq_headers,
        json={
            "from_manager_user_id": "U002",
            "to_manager_user_id": "U005",
            "store_codes": ["S004"],
            "note": "华东区域拆分管理",
        },
    )
    assert transfer_resp.status_code == 200, transfer_resp.text
    assert transfer_resp.json()["transferred_store_codes"] == ["S004"]

    async with fresh_env.factory() as session:
        s004 = await session.scalar(select(Store).where(Store.store_code == "S004"))
        assert s004.region_manager_user_id == "U005"
        audit_reassign = await session.scalar(
            select(AuditLog).where(AuditLog.action == "manager_reassign_stores")
        )
        assert audit_reassign is not None
        assert "S004" in audit_reassign.summary

    # Verify overview reflects final ownership
    ov_after = (await org_client.get("/api/v1/org/overview", headers=hq_headers)).json()
    u002_after = next(u for u in ov_after["staff"] if u["user_id"] == "U002")
    u005_after = next(u for u in ov_after["staff"] if u["user_id"] == "U005")
    assert u002_after["managed_store_codes"] == ["S001", "S002"]
    assert u005_after["managed_store_codes"] == ["S003", "S004"]


# ---------------------------------------------------------------------------
# 3. System Administrator Ops Monitor Flow
# ---------------------------------------------------------------------------
async def test_sys_admin_health_probes_and_integrations(
    org_client: httpx.AsyncClient, fresh_env, monkeypatch
):
    admin_headers = _auth_header("system_admin")

    # Seed sample Redis keys so key scanner reports > 0
    await fresh_env.redis.setex("dashboard:sample", 60, "1")
    await fresh_env.redis.setex("sms:rate:13800138001", 60, "1")

    # Case A: Mock MCP Server /health -> 200 OK
    class HealthyMCPClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url: str):
            return httpx.Response(200, json={"status": "ok", "service": "mcp-server"})

    monkeypatch.setattr(sys_monitor.httpx, "AsyncClient", HealthyMCPClient)

    h_resp = await org_client.get("/api/v1/admin/health", headers=admin_headers)
    assert h_resp.status_code == 200, h_resp.text
    snap = h_resp.json()
    assert snap["overall_status"] == "healthy"
    svc_map = {s["key"]: s for s in snap["services"]}
    assert svc_map["mysql_rw"]["status"] == "up"
    assert svc_map["mysql_rw"]["latency_ms"] is not None
    assert svc_map["redis"]["status"] == "up"
    assert svc_map["mcp_server"]["status"] == "up"
    assert svc_map["fastapi_gateway"]["status"] == "up"
    assert snap["metrics"]["total_stores"] == 5
    assert snap["metrics"]["total_users"] == 9
    assert snap["metrics"]["redis_cached_keys"] >= 2
    # Must not leak secrets
    raw_text = h_resp.text.lower()
    assert "password" not in raw_text
    assert "api_key" not in raw_text

    # Case B: MCP Server unreachable -> degraded
    class UnreachableMCPClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url: str):
            raise httpx.ConnectError("Connection refused")

    monkeypatch.setattr(sys_monitor.httpx, "AsyncClient", UnreachableMCPClient)
    h_deg = await org_client.get("/api/v1/admin/health", headers=admin_headers)
    assert h_deg.status_code == 200
    assert h_deg.json()["overall_status"] == "degraded"
    deg_mcp = next(s for s in h_deg.json()["services"] if s["key"] == "mcp_server")
    assert deg_mcp["status"] == "down"


async def test_sys_admin_users_toggle_audit_and_cache_refresh(
    org_client: httpx.AsyncClient, fresh_env
):
    admin_headers = _auth_header("system_admin")

    # 1. List users: must never expose password_hash
    u_resp = await org_client.get("/api/v1/admin/users", headers=admin_headers)
    assert u_resp.status_code == 200
    users = u_resp.json()["items"]
    assert len(users) == 9
    for u in users:
        assert "password_hash" not in u

    # 2. Cannot disable self (U000)
    self_toggle = await org_client.post(
        "/api/v1/admin/users/U000/toggle-active", headers=admin_headers
    )
    assert self_toggle.status_code == 400
    assert self_toggle.json()["detail"]["code"] == "CANNOT_DISABLE_SELF"

    # 3. Disable and re-enable U004
    t_off = await org_client.post("/api/v1/admin/users/U004/toggle-active", headers=admin_headers)
    assert t_off.status_code == 200
    assert t_off.json()["is_active"] is False

    t_on = await org_client.post("/api/v1/admin/users/U004/toggle-active", headers=admin_headers)
    assert t_on.status_code == 200
    assert t_on.json()["is_active"] is True

    # 4. Refresh preaggregated caches
    c_resp = await org_client.post("/api/v1/admin/cache/refresh", headers=admin_headers)
    assert c_resp.status_code == 200
    c_body = c_resp.json()
    assert c_body["refreshed"] is True
    assert c_body["cached_keys"] > 0

    # 5. Audit logs contain toggle + cache_refresh events
    a_resp = await org_client.get("/api/v1/admin/audit-logs?limit=50", headers=admin_headers)
    assert a_resp.status_code == 200
    actions = [item["action"] for item in a_resp.json()["items"]]
    assert "user_toggle_active" in actions
    assert "cache_refresh" in actions


async def test_director_update_store_metadata_and_coordinates(
    org_client: httpx.AsyncClient, fresh_env
):
    # Non-director blocked with 403
    for bad_role in ("store_manager", "region_manager", "system_admin"):
        r = await org_client.post(
            "/api/v1/org/stores/S001/update",
            headers=_auth_header(bad_role),
            json={
                "store_name": "非法改名",
                "region_code": "CENTRAL",
                "region_name": "华中大区",
                "city": "长沙",
                "address": "岳麓区尖山印象",
                "latitude": 28.2282,
                "longitude": 112.9388,
                "status": "open",
            },
        )
        assert r.status_code == 403

    hq_headers = _auth_header("hq_director")
    upd = await org_client.post(
        "/api/v1/org/stores/S003/update",
        headers=hq_headers,
        json={
            "store_name": "长沙尖山印象旗舰店",
            "region_code": "CENTRAL",
            "region_name": "华中大区",
            "city": "长沙",
            "address": "长沙市岳麓区尖山印象1号",
            "latitude": 28.2282,
            "longitude": 112.9388,
            "status": "open",
        },
    )
    assert upd.status_code == 200, upd.text
    body = upd.json()
    assert body["store_name"] == "长沙尖山印象旗舰店"
    assert body["city"] == "长沙"
    assert body["latitude"] == 28.2282
    assert body["longitude"] == 112.9388
    assert body["region_code"] == "CENTRAL"

    # Verify manager title synced and audit log written
    ov = await org_client.get("/api/v1/org/overview", headers=hq_headers)
    assert ov.status_code == 200
    sun_lei = next(u for u in ov.json()["staff"] if u["user_id"] == "U005")
    assert sun_lei["title"] == "长沙尖山印象旗舰店 · 店长"
    actions = [a["action"] for a in ov.json()["recent_audits"]]
    assert "store_update" in actions
