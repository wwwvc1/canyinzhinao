"""Automated tests for Round 7 Worktree 3: Director National Store Health Map."""

from __future__ import annotations

from fastapi import FastAPI
import httpx
import pytest

from backend.app.api import auth, store_map
from conftest import login_headers

EXPECTED_COORDS = {
    "S001": (31.2243, 121.4453, "林志远", "周明"),
    "S002": (31.1930, 121.4380, "吴芳", "周明"),
    "S003": (30.2590, 120.1650, "孙磊", "周明"),
    "S004": (32.0415, 118.7841, "何敏", "周明"),
    "S005": (39.9087, 116.4590, "赵凯", "李强"),
}


@pytest.fixture
async def map_api(fresh_env):
    """ASGI test client mounting auth + store_map routers without touching main.py."""
    test_app = FastAPI()
    test_app.include_router(auth.router)
    test_app.include_router(store_map.router)

    transport = httpx.ASGITransport(app=test_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


async def test_store_map_rbac_only_hq_director_allowed(map_api):
    unauth = await map_api.get("/api/v1/map/stores")
    assert unauth.status_code == 401

    for forbidden_role in ("store_manager", "region_manager", "system_admin"):
        headers = await login_headers(map_api, forbidden_role)
        resp = await map_api.get("/api/v1/map/stores", headers=headers)
        assert resp.status_code == 403, f"Expected 403 for {forbidden_role}, got {resp.status_code}"
        assert resp.json()["detail"]["code"] == "FORBIDDEN_ROLE"


async def test_store_map_hq_director_7d_and_30d(map_api):
    hq_headers = await login_headers(map_api, "hq_director")

    resp_7d = await map_api.get("/api/v1/map/stores?days=7", headers=hq_headers)
    assert resp_7d.status_code == 200, resp_7d.text
    body_7d = resp_7d.json()

    assert body_7d["period"]["days"] == 7
    summary = body_7d["summary"]
    points = body_7d["points"]

    assert summary["total_stores"] == 5
    assert len(points) == 5
    assert (
        summary["healthy_count"] + summary["warning_count"] + summary["critical_count"]
        == summary["total_stores"]
    )
    assert summary["total_revenue"] == round(sum(p["period_revenue"] for p in points), 2)
    assert summary["total_revenue"] > 0

    by_code = {p["store_code"]: p for p in points}
    assert set(by_code.keys()) == set(EXPECTED_COORDS.keys())

    for code, (lat, lon, mgr, rmgr) in EXPECTED_COORDS.items():
        pt = by_code[code]
        assert pt["latitude"] == pytest.approx(lat, abs=1e-4)
        assert pt["longitude"] == pytest.approx(lon, abs=1e-4)
        assert pt["manager_name"] == mgr
        assert pt["region_manager_name"] == rmgr
        assert pt["period_revenue"] > 0
        assert pt["today_revenue"] > 0
        assert pt["period_orders"] > 0
        assert pt["avg_ticket"] > 0
        assert pt["top_dish_name"]

    # S001 has 2 distinct high/medium loss alerts (ING001 + ING012) -> critical (#BA1A1A)
    s001 = by_code["S001"]
    assert s001["health_level"] in ("critical", "warning")
    assert s001["health_level"] == "critical"
    assert s001["health_color"] == "#BA1A1A"
    assert s001["alert_count"] >= 2

    # S003 has 1 medium alert (ING010) -> warning (#D97706)
    s003 = by_code["S003"]
    assert s003["health_level"] == "warning"
    assert s003["health_color"] == "#D97706"
    assert s003["alert_count"] == 1

    # 30-day window check
    resp_30d = await map_api.get("/api/v1/map/stores?days=30", headers=hq_headers)
    assert resp_30d.status_code == 200, resp_30d.text
    body_30d = resp_30d.json()
    assert body_30d["period"]["days"] == 30
    assert body_30d["summary"]["total_stores"] == 5
    by_code_30d = {p["store_code"]: p for p in body_30d["points"]}
    for code in EXPECTED_COORDS:
        assert by_code_30d[code]["period_revenue"] >= by_code[code]["period_revenue"]

    # Bounds validation
    bad = await map_api.get("/api/v1/map/stores?days=31", headers=hq_headers)
    assert bad.status_code == 422
