"""MCP standard protocol, zero-trust HMAC auth, dynamic tool filtering & read-only resources.

All MCP interactions go through the official Python MCP SDK over real Streamable
HTTP transport, routed through `mcp.streamable_http_app()` with an httpx ASGI
transport. No mock protocol layer is used for the assertions below.
"""

from __future__ import annotations

import base64
import json
from contextlib import asynccontextmanager
from datetime import date, timedelta

import pytest

from conftest import (
    FORBIDDEN_IDENTITY_KEYS,
    mcp_session,
    signed_context_headers,
    tool_result_payload,
)


@asynccontextmanager
async def running_mcp_app():
    """Run a *fresh* official Streamable HTTP session manager inside the current task."""
    import mcp_server.server as server_mod

    # StreamableHTTPSessionManager.run() may only be called once, so reset the
    # lazily-created manager to get a clean instance for every test.
    server_mod.mcp._session_manager = None
    app = server_mod.mcp.streamable_http_app()
    async with app.router.lifespan_context(app):
        yield app


def resource_payload(result) -> dict:
    text = result.contents[0].text
    return json.loads(text)


async def _list_tools(app, role: str):
    async with mcp_session(app, signed_context_headers(role=role)) as session:
        result = await session.list_tools()
        return result.tools


async def test_all_tool_schemas_have_no_identity_fields(fresh_env):
    async with running_mcp_app() as app:
        tools = await _list_tools(app, "hq_director")
        names = {tool.name for tool in tools}
        assert len(tools) == 11, names
        assert names == {
            "query_store_revenue",
            "query_dish_sales_ranking",
            "query_inventory_status",
            "analyze_loss_attribution",
            "query_member_metrics",
            "find_replenishment_sources",
            "create_replenishment_request",
            "query_multi_store_comparison",
            "approve_replenishment_request",
            "query_hq_region_overview",
            "compare_metrics",
        }

        collected_store_code_keys: set[str] = set()
        for tool in tools:
            schema = tool.inputSchema or {}
            properties = schema.get("properties", {})
            assert "properties" in schema
            for key in properties:
                assert key not in FORBIDDEN_IDENTITY_KEYS, f"{tool.name} leaks identity field {key}"
                if key.endswith("_store_code"):
                    collected_store_code_keys.add(key)
        # Business fields explicitly allowed by the frozen contract only.
        assert collected_store_code_keys <= {"target_store_code", "source_store_code"}


async def test_role_based_dynamic_tool_filtering(fresh_env):
    from mcp_server.auth import ROLE_ALLOWED_TOOLS

    async with running_mcp_app() as app:
        store_tools = {t.name for t in await _list_tools(app, "store_manager")}
        region_tools = {t.name for t in await _list_tools(app, "region_manager")}
        hq_tools = {t.name for t in await _list_tools(app, "hq_director")}

    assert store_tools == ROLE_ALLOWED_TOOLS["store_manager"]
    assert len(store_tools) == 8
    for blocked in ("query_multi_store_comparison", "approve_replenishment_request", "query_hq_region_overview"):
        assert blocked not in store_tools

    assert region_tools == ROLE_ALLOWED_TOOLS["region_manager"]
    assert len(region_tools) == 10
    assert "query_hq_region_overview" not in region_tools
    assert "query_multi_store_comparison" in region_tools
    assert "approve_replenishment_request" in region_tools

    assert len(hq_tools) == 11
    assert region_tools < hq_tools
    assert store_tools < region_tools


async def test_call_tool_second_layer_permission_interception(fresh_env):
    """Hidden tools and cross-store lookups must be rejected at call_tool level too."""
    async with running_mcp_app() as app:
        async with mcp_session(app, signed_context_headers(role="store_manager")) as session:
            hidden = await session.call_tool(
                "query_multi_store_comparison",
                {"date_from": "2026-01-01", "date_to": "2026-01-02", "metric": "revenue"},
            )
            assert hidden.isError is True
            hidden_text = "".join(b.text for b in hidden.content if getattr(b, "text", None))
            assert "零信任" in hidden_text or "无权" in hidden_text

            cross_store = await session.call_tool(
                "query_store_revenue",
                {"date_from": "2026-01-01", "date_to": "2026-01-02", "target_store_code": "S005"},
            )
            assert cross_store.isError is True
            cross_text = "".join(b.text for b in cross_store.content if getattr(b, "text", None))
            assert "S005" in cross_text and ("越权" in cross_text or "无权" in cross_text)

        # region_manager may not touch the HQ-only overview either.
        async with mcp_session(app, signed_context_headers(role="region_manager")) as session:
            hq_only = await session.call_tool(
                "query_hq_region_overview", {"date_from": "2026-01-01", "date_to": "2026-01-02"}
            )
            assert hq_only.isError is True


async def test_hmac_signature_rejection_missing_tampered_and_bad_signature(fresh_env):
    """Missing, tampered and mis-signed identity envelopes must all be rejected."""
    good = signed_context_headers(role="store_manager")

    tampered = dict(good)
    tampered_ctx = dict(json.loads(base64.urlsafe_b64decode(good["x-user-context"])))
    tampered_ctx["store_code"] = "S005"
    tampered["x-user-context"] = base64.urlsafe_b64encode(
        json.dumps(tampered_ctx, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")

    bad_signature = dict(good)
    bad_signature["x-context-signature"] = "0" * 64

    async with running_mcp_app() as app:
        for label, headers in (("missing", {}), ("tampered", tampered), ("bad_signature", bad_signature)):
            with pytest.raises(Exception) as excinfo:  # noqa: PT011 - transport errors vary
                async with mcp_session(app, headers, raise_app_exceptions=False) as session:
                    await session.list_tools()
            assert excinfo.value is not None, label


async def test_max_rows_hard_cap_and_read_only_resources(fresh_env):
    from mcp_server.server import MAX_ROWS

    assert MAX_ROWS == 200

    async with running_mcp_app() as app:
        async with mcp_session(app, signed_context_headers(role="store_manager")) as session:
            capped = await session.call_tool("query_inventory_status", {"limit": 200})
            assert capped.isError is False
            payload = tool_result_payload(capped)
            assert payload["max_rows_limit"] == 200
            assert payload["row_count"] <= 200
            assert payload["scope_store_codes"] == ["S001"]

            over_limit = await session.call_tool("query_inventory_status", {"limit": 500})
            assert over_limit.isError is True

            summary = resource_payload(await session.read_resource("store://summary/daily"))
            assert summary["scope"]["store_codes"] == ["S001"]
            assert "today_revenue" in summary and "avg_loss_rate_pct" in summary

            alerts = resource_payload(await session.read_resource("store://inventory/alerts"))
            assert isinstance(alerts["alerts"], list)
            assert all(a["store_code"] == "S001" for a in alerts["alerts"])

            caps = resource_payload(await session.read_resource("auth://current/capabilities"))
            assert caps["injected_context"]["role"] == "store_manager"
            assert caps["injected_context"]["store_code"] == "S001"
            assert len(caps["visible_tools"]) == 8
            assert len(caps["blocked_tools"]) == 3
            assert set(caps["resources"]) == {
                "store://summary/daily",
                "store://inventory/alerts",
                "auth://current/capabilities",
            }


async def test_storyline_loss_attribution_and_replenishment_sources(fresh_env):
    today = date.today()
    date_from = (today - timedelta(days=2)).isoformat()
    date_to = today.isoformat()

    async with running_mcp_app() as app:
        async with mcp_session(app, signed_context_headers(role="store_manager")) as session:
            loss = await session.call_tool(
                "analyze_loss_attribution",
                {"date_from": date_from, "date_to": date_to, "ingredient_name": "谷饲肥牛"},
            )
            assert loss.isError is False
            loss_payload = tool_result_payload(loss)
            summary = loss_payload["summary"]
            assert summary["actual_loss_rate_pct"] == pytest.approx(8.6, abs=0.11)
            assert summary["baseline_loss_rate_pct"] == pytest.approx(3.0, abs=0.01)
            assert summary["excess_loss_qty"] == pytest.approx(11.2, abs=0.1)
            assert all(r["store_code"] == "S001" for r in loss_payload["records"])

            sources = await session.call_tool(
                "find_replenishment_sources", {"ingredient_code": "ING001", "required_qty": 25}
            )
            assert sources.isError is False
            src_payload = tool_result_payload(sources)
            assert src_payload["target_store_code"] == "S001"
            assert src_payload["ingredient_name"] == "谷饲肥牛"
            top = src_payload["candidates"][0]
            assert top["source_store_code"] == "S002"
            assert top["source_store_name"] == "上海徐汇美罗店"
            assert top["estimated_distance_km"] == pytest.approx(4.2, abs=0.05)
            assert top["transferable_qty"] >= 25
            assert top["meets_required_qty"] is True
