"""Automated tests for Round 6 unified MCP tool `compare_metrics` & ECharts builder."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date, timedelta

from langchain_core.messages import HumanMessage

from conftest import (
    FORBIDDEN_IDENTITY_KEYS,
    mcp_session,
    signed_context_headers,
    tool_result_payload,
)


@asynccontextmanager
async def running_mcp_app():
    import mcp_server.server as server_mod

    server_mod.mcp._session_manager = None
    app = server_mod.mcp.streamable_http_app()
    async with app.router.lifespan_context(app):
        yield app


async def test_compare_metrics_schema_zero_trust(fresh_env):
    async with running_mcp_app() as app:
        async with mcp_session(app, signed_context_headers(role="store_manager")) as session:
            tools = (await session.list_tools()).tools
            cm = next((t for t in tools if t.name == "compare_metrics"), None)
            assert cm is not None
            props = (cm.inputSchema or {}).get("properties", {})
            for key in props:
                assert key not in FORBIDDEN_IDENTITY_KEYS, f"compare_metrics leaks identity key {key}"
            assert set(props.keys()) >= {
                "mode",
                "date_from",
                "date_to",
                "compare_date_from",
                "compare_date_to",
                "target_stores",
                "metric",
            }


async def test_compare_metrics_period_compare_and_charts(fresh_env):
    from backend.app.agent.charts import build_charts_from_tool_traces
    from backend.app.agent.graph import _summarize_tool_result, classify_intent_node

    today = date.today()
    yesterday = today - timedelta(days=1)
    week_start = today - timedelta(days=6)

    async with running_mcp_app() as app:
        # 1. store_manager: single-day today vs yesterday
        async with mcp_session(app, signed_context_headers(role="store_manager")) as session:
            res_single = await session.call_tool(
                "compare_metrics",
                {
                    "mode": "period_compare",
                    "date_from": today.isoformat(),
                    "date_to": today.isoformat(),
                    "compare_date_from": yesterday.isoformat(),
                    "compare_date_to": yesterday.isoformat(),
                    "metric": "revenue",
                },
            )
            assert res_single.isError is False
            p_single = tool_result_payload(res_single)
            assert p_single["mode"] == "period_compare"
            assert p_single["scope_store_codes"] == ["S001"]
            assert p_single["period_a"]["summary"]["orders"] >= 218
            assert p_single["period_b"]["summary"]["orders"] > 0
            assert "revenue" in p_single["deltas"]
            assert "delta_pct" in p_single["deltas"]["revenue"]

            charts_single = build_charts_from_tool_traces(
                [{"tool": "compare_metrics", "raw_result": p_single}]
            )
            assert len(charts_single) == 1
            assert charts_single[0]["title"] == "A/B 双周期营收与客单价对比"
            assert len(charts_single[0]["echarts_option"]["series"]) == 2

            # 2. 7-day auto-adjacent compare on dish_sales
            res_7d = await session.call_tool(
                "compare_metrics",
                {
                    "mode": "period_compare",
                    "date_from": week_start.isoformat(),
                    "date_to": today.isoformat(),
                    "metric": "dish_sales",
                },
            )
            assert res_7d.isError is False
            p_7d = tool_result_payload(res_7d)
            assert len(p_7d["period_a"]["daily_trend"]) == 7
            assert len(p_7d["period_b"]["daily_trend"]) == 7
            charts_dish = build_charts_from_tool_traces(
                [{"tool": "compare_metrics", "raw_result": p_7d}]
            )
            assert len(charts_dish) == 1
            assert charts_dish[0]["title"] == "A/B 周期菜品销量对比"

    rows, summary = _summarize_tool_result("compare_metrics", p_single)
    assert rows == 1
    assert "A/B 双周期对比" in summary

    intent_res = await classify_intent_node(
        {"messages": [HumanMessage(content="把静安店和徐汇店近7天营业额做个PK")]}
    )
    assert intent_res["intent"] == "store_comparison"


async def test_compare_metrics_store_pk_and_rbac_interception(fresh_env):
    from backend.app.agent.charts import build_charts_from_tool_traces
    from backend.app.agent.graph import _summarize_tool_result

    today = date.today()
    week_start = today - timedelta(days=6)

    async with running_mcp_app() as app:
        # 1. store_manager calling store_pk -> PERMISSION_DENIED
        async with mcp_session(app, signed_context_headers(role="store_manager")) as session:
            denied = await session.call_tool(
                "compare_metrics",
                {
                    "mode": "store_pk",
                    "date_from": week_start.isoformat(),
                    "date_to": today.isoformat(),
                    "target_stores": ["静安店", "徐汇店"],
                },
            )
            p_denied = tool_result_payload(denied)
            assert p_denied["error"] == "PERMISSION_DENIED"
            assert "零信任拦截" in p_denied["message"]

        # 2. region_manager pulling S005 北京国贸店 into store_pk -> PERMISSION_DENIED
        async with mcp_session(app, signed_context_headers(role="region_manager")) as session:
            cross_denied = await session.call_tool(
                "compare_metrics",
                {
                    "mode": "store_pk",
                    "date_from": week_start.isoformat(),
                    "date_to": today.isoformat(),
                    "target_stores": ["静安店", "北京国贸店"],
                },
            )
            p_cross = tool_result_payload(cross_denied)
            assert p_cross["error"] == "PERMISSION_DENIED"
            assert "S005" in p_cross["message"]

            # 3. region_manager valid Chinese short names ["静安店", "徐汇店"] -> S001, S002
            ok_rm = await session.call_tool(
                "compare_metrics",
                {
                    "mode": "store_pk",
                    "date_from": week_start.isoformat(),
                    "date_to": today.isoformat(),
                    "target_stores": ["静安店", "徐汇店"],
                    "metric": "overview",
                },
            )
            assert ok_rm.isError is False
            p_ok = tool_result_payload(ok_rm)
            assert p_ok["mode"] == "store_pk"
            assert p_ok["scope_store_codes"] == ["S001", "S002"]
            assert p_ok["head_to_head"] is not None
            assert len(p_ok["head_to_head"]["metrics"]) == 5
            assert len(p_ok["daily_series"]["dates"]) == 7
            assert len(p_ok["dish_matrix"]) == 6

            charts_pk = build_charts_from_tool_traces(
                [{"tool": "compare_metrics", "raw_result": p_ok}]
            )
            assert len(charts_pk) == 2
            assert charts_pk[0]["title"] == "多店分日营收趋势 PK"
            assert charts_pk[1]["title"] == "多店热销菜品销量 PK 矩阵"

            rows, summary = _summarize_tool_result("compare_metrics", p_ok)
            assert rows == 2
            assert "2 店深度 PK" in summary

        # 4. hq_director can PK cross-region ["静安店", "国贸店"] -> S001, S005
        async with mcp_session(app, signed_context_headers(role="hq_director")) as session:
            ok_hq = await session.call_tool(
                "compare_metrics",
                {
                    "mode": "store_pk",
                    "date_from": week_start.isoformat(),
                    "date_to": today.isoformat(),
                    "target_stores": ["静安店", "国贸店"],
                },
            )
            assert ok_hq.isError is False
            p_hq = tool_result_payload(ok_hq)
            assert p_hq["scope_store_codes"] == ["S001", "S005"]
            assert p_hq["head_to_head"] is not None
