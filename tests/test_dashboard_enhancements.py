"""Automated tests for Round 5 dashboard enhancements:
1. Role-scoped store search & single-store overview filtering (+403 zero-trust guard)
2. Chart drill-down detail across presets (today/7d/30d/single_date/custom_range) + A/B compare
3. Multi-store / head-to-head comparison (+403 RBAC for store_manager and cross-region)
"""

from __future__ import annotations

from datetime import date, timedelta

from conftest import login_headers


async def test_dashboard_overview_store_filter_and_zero_trust(api):
    # 1. store_manager: only S001 authorized
    sm_headers = await login_headers(api, "store_manager")
    sm_base = await api.get("/api/v1/dashboard/overview?days=7", headers=sm_headers)
    assert sm_base.status_code == 200
    sm_body = sm_base.json()
    assert sm_body["scope"]["selected_store_code"] is None
    assert [s["store_code"] for s in sm_body["available_stores"]] == ["S001"]

    sm_ok = await api.get("/api/v1/dashboard/overview?days=7&store_code=S001", headers=sm_headers)
    assert sm_ok.status_code == 200
    assert sm_ok.json()["scope"]["selected_store_code"] == "S001"
    assert sm_ok.json()["scope"]["store_codes"] == ["S001"]

    sm_forbidden = await api.get("/api/v1/dashboard/overview?days=7&store_code=S002", headers=sm_headers)
    assert sm_forbidden.status_code == 403
    assert sm_forbidden.json()["detail"]["code"] == "FORBIDDEN_STORE"

    # 2. region_manager: EAST 4 stores authorized, S005 blocked
    rm_headers = await login_headers(api, "region_manager")
    rm_base = await api.get("/api/v1/dashboard/overview?days=7", headers=rm_headers)
    assert rm_base.status_code == 200
    rm_body = rm_base.json()
    assert [s["store_code"] for s in rm_body["available_stores"]] == ["S001", "S002", "S003", "S004"]

    rm_s002 = await api.get("/api/v1/dashboard/overview?days=7&store_code=S002", headers=rm_headers)
    assert rm_s002.status_code == 200
    rm_s002_body = rm_s002.json()
    assert rm_s002_body["scope"]["selected_store_code"] == "S002"
    assert rm_s002_body["scope"]["store_codes"] == ["S002"]
    assert len(rm_s002_body["store_comparison"]) == 1
    assert rm_s002_body["store_comparison"][0]["store_code"] == "S002"
    # Full authorized list remains intact for the combobox
    assert len(rm_s002_body["available_stores"]) == 4

    rm_forbidden = await api.get("/api/v1/dashboard/overview?days=7&store_code=S005", headers=rm_headers)
    assert rm_forbidden.status_code == 403
    assert rm_forbidden.json()["detail"]["code"] == "FORBIDDEN_STORE"

    # 3. hq_director: all 5 stores authorized including S005
    hq_headers = await login_headers(api, "hq_director")
    hq_s005 = await api.get("/api/v1/dashboard/overview?days=7&store_code=S005", headers=hq_headers)
    assert hq_s005.status_code == 200
    hq_s005_body = hq_s005.json()
    assert hq_s005_body["scope"]["selected_store_code"] == "S005"
    assert len(hq_s005_body["available_stores"]) == 5
    assert len(hq_s005_body["store_comparison"]) == 1
    assert hq_s005_body["store_comparison"][0]["store_code"] == "S005"


async def test_chart_detail_presets_and_compare_periods(api):
    today = date.today()
    yesterday = today - timedelta(days=1)
    three_days_ago = today - timedelta(days=3)

    rm_headers = await login_headers(api, "region_manager")
    sm_headers = await login_headers(api, "store_manager")

    # 1. Presets: today, 7d, 30d, single_date, custom_range
    r_today = await api.get(
        "/api/v1/dashboard/chart-detail?chart_type=revenue_trend&preset=today",
        headers=rm_headers,
    )
    assert r_today.status_code == 200
    b_today = r_today.json()
    assert b_today["primary_period"]["date_from"] == today.isoformat()
    assert b_today["primary_period"]["date_to"] == today.isoformat()
    assert len(b_today["primary_period"]["rows"]) == 1
    assert b_today["compare_period"] is None

    r_7d = await api.get(
        "/api/v1/dashboard/chart-detail?chart_type=top_dishes&preset=7d&store_code=S001",
        headers=rm_headers,
    )
    assert r_7d.status_code == 200
    b_7d = r_7d.json()
    assert b_7d["scope"]["selected_store_code"] == "S001"
    assert len(b_7d["primary_period"]["rows"]) > 0
    assert b_7d["primary_period"]["summary"]["total_sales_qty"] > 0

    r_30d = await api.get(
        "/api/v1/dashboard/chart-detail?chart_type=member_tiers&preset=30d",
        headers=rm_headers,
    )
    assert r_30d.status_code == 200
    assert len(r_30d.json()["primary_period"]["rows"]) > 0

    # 2. Single date vs explicit compare single date
    r_cmp_single = await api.get(
        f"/api/v1/dashboard/chart-detail?chart_type=revenue_trend&preset=single_date"
        f"&date_from={today.isoformat()}&compare_enabled=true"
        f"&compare_date_from={yesterday.isoformat()}&compare_date_to={yesterday.isoformat()}",
        headers=sm_headers,
    )
    assert r_cmp_single.status_code == 200
    b_cmp_single = r_cmp_single.json()
    assert b_cmp_single["primary_period"]["date_from"] == today.isoformat()
    assert b_cmp_single["compare_period"]["date_from"] == yesterday.isoformat()
    assert "revenue" in b_cmp_single["comparison_deltas"]
    assert "delta" in b_cmp_single["comparison_deltas"]["revenue"]

    # 3. Custom range + auto-adjacent compare period
    r_cmp_range = await api.get(
        f"/api/v1/dashboard/chart-detail?chart_type=store_comparison&preset=custom_range"
        f"&date_from={three_days_ago.isoformat()}&date_to={today.isoformat()}&compare_enabled=true",
        headers=rm_headers,
    )
    assert r_cmp_range.status_code == 200
    b_cmp_range = r_cmp_range.json()
    assert len(b_cmp_range["primary_period"]["rows"]) == 4
    assert b_cmp_range["compare_period"] is not None
    assert len(b_cmp_range["compare_period"]["rows"]) == 4
    assert "revenue" in b_cmp_range["comparison_deltas"]

    # 4. Zero-trust & validation errors
    forbidden = await api.get(
        "/api/v1/dashboard/chart-detail?chart_type=revenue_trend&preset=7d&store_code=S005",
        headers=rm_headers,
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["detail"]["code"] == "FORBIDDEN_STORE"

    invalid_range = await api.get(
        f"/api/v1/dashboard/chart-detail?chart_type=revenue_trend&preset=custom_range"
        f"&date_from={today.isoformat()}&date_to={yesterday.isoformat()}",
        headers=rm_headers,
    )
    assert invalid_range.status_code == 422


async def test_store_compare_rbac_head_to_head_and_multi_store(api):
    sm_headers = await login_headers(api, "store_manager")
    rm_headers = await login_headers(api, "region_manager")
    hq_headers = await login_headers(api, "hq_director")

    # 1. store_manager is strictly forbidden
    sm_resp = await api.get(
        "/api/v1/dashboard/store-compare?store_codes=S001,S002&preset=7d",
        headers=sm_headers,
    )
    assert sm_resp.status_code == 403
    assert sm_resp.json()["detail"]["code"] == "FORBIDDEN_ROLE"

    # 2. region_manager passing out-of-region store S005 is forbidden
    rm_cross = await api.get(
        "/api/v1/dashboard/store-compare?store_codes=S001,S005&preset=7d",
        headers=rm_headers,
    )
    assert rm_cross.status_code == 403
    assert rm_cross.json()["detail"]["code"] == "FORBIDDEN_STORE"

    # 3. Less than 2 stores rejected
    rm_one = await api.get(
        "/api/v1/dashboard/store-compare?store_codes=S001&preset=7d",
        headers=rm_headers,
    )
    assert rm_one.status_code == 400
    assert rm_one.json()["detail"]["code"] == "MIN_STORES_REQUIRED"

    # 4. Two-store head-to-head PK for region_manager
    rm_two = await api.get(
        "/api/v1/dashboard/store-compare?store_codes=S001,S002&preset=7d",
        headers=rm_headers,
    )
    assert rm_two.status_code == 200
    b_two = rm_two.json()
    assert [s["store_code"] for s in b_two["stores"]] == ["S001", "S002"]
    assert b_two["head_to_head"] is not None
    assert b_two["head_to_head"]["store_a"]["store_code"] == "S001"
    assert b_two["head_to_head"]["store_b"]["store_code"] == "S002"
    assert len(b_two["head_to_head"]["metrics"]) == 5
    assert len(b_two["daily_series"]["dates"]) == 7
    assert len(b_two["daily_series"]["series"]) == 2
    assert len(b_two["dish_matrix"]) > 0
    assert set(b_two["dish_matrix"][0]["by_store"].keys()) == {"S001", "S002"}

    # 5. Multi-store (3 stores) across regions for hq_director
    today = date.today()
    start = today - timedelta(days=4)
    hq_three = await api.get(
        f"/api/v1/dashboard/store-compare?store_codes=S001,S003,S005"
        f"&preset=custom_range&date_from={start.isoformat()}&date_to={today.isoformat()}",
        headers=hq_headers,
    )
    assert hq_three.status_code == 200
    b_three = hq_three.json()
    assert [s["store_code"] for s in b_three["stores"]] == ["S001", "S003", "S005"]
    assert b_three["head_to_head"] is None
    assert len(b_three["daily_series"]["dates"]) == 5
    assert len(b_three["daily_series"]["series"]) == 3
    assert set(b_three["dish_matrix"][0]["by_store"].keys()) == {"S001", "S003", "S005"}
