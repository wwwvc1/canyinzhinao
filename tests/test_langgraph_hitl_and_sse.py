"""LangGraph state graph, Human-in-the-loop interrupt/resume, SSE protocol & distributed lock."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import select

from conftest import FakeAsyncLock, login_headers, parse_sse


def test_build_thread_id_strict_tenant_isolation():
    from backend.app.core.security import DEMO_ACCOUNTS, build_thread_id

    store = build_thread_id(DEMO_ACCOUNTS["store_manager"], "sess_1")
    region = build_thread_id(DEMO_ACCOUNTS["region_manager"], "sess_1")
    hq = build_thread_id(DEMO_ACCOUNTS["hq_director"], "sess_1")

    assert store == "tenant:EAST:S001:store_manager:sess_1"
    assert region == "tenant:EAST:EAST_ALL:region_manager:sess_1"
    assert hq == "tenant:ALL:ALL:hq_director:sess_1"
    assert len({store, region, hq}) == 3
    # same identity, different session -> different thread
    assert build_thread_id(DEMO_ACCOUNTS["store_manager"], "sess_2") != store


async def test_init_agent_graph_wires_official_async_redis_saver(monkeypatch):
    import backend.app.agent.graph as graph_mod
    from backend.app.core.config import get_settings

    created = {}

    class FakeAsyncRedisSaver:
        def __init__(self, redis_url=None, **kwargs):
            created["redis_url"] = redis_url
            created["instance"] = self
            self.setup_called = False
            self.exit_called = False

        async def asetup(self):
            self.setup_called = True

        async def __aexit__(self, exc_type, exc, tb):
            self.exit_called = True
            return False

    class FakeBuilder:
        def compile(self, checkpointer=None, **kwargs):
            created["checkpointer"] = checkpointer
            return "compiled-graph"

    monkeypatch.setattr(graph_mod, "AsyncRedisSaver", FakeAsyncRedisSaver)
    monkeypatch.setattr(graph_mod, "build_state_graph", lambda: FakeBuilder())
    graph_mod._compiled_graph = None
    graph_mod._redis_checkpointer = None
    try:
        compiled = await graph_mod.init_agent_graph()
        assert compiled == "compiled-graph"
        assert created["redis_url"] == get_settings().REDIS_URL
        assert created["instance"].setup_called is True
        assert created["checkpointer"] is created["instance"]
        assert graph_mod._redis_checkpointer is created["instance"]
    finally:
        await graph_mod.close_agent_graph()
    assert created["instance"].exit_called is True


async def test_hitl_approve_end_to_end(fresh_env, hitl_agent, api):
    from backend.app.db.models import ReplenishmentRequest

    headers = await login_headers(api, "store_manager")
    session_id = "sess_hitl_approve"

    response = await api.post(
        "/api/v1/chat/stream",
        headers=headers,
        json={"session_id": session_id, "message": "排查静安店最近3天肥牛损耗并申请跨店调拨25kg"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-accel-buffering"] == "no"
    assert "no-cache" in response.headers["cache-control"].lower()

    events = dict()
    ordered = parse_sse(response.text)
    names = [name for name, _ in ordered]
    for name, payload in ordered:
        events.setdefault(name, []).append(payload)

    for required in ("thinking", "tool_call", "tool_result", "chart", "interrupt", "done"):
        assert required in events, f"missing SSE event {required}: {names}"

    assert {tc["tool"] for tc in events["tool_call"]} == {
        "analyze_loss_attribution",
        "find_replenishment_sources",
        "create_replenishment_request",
    }

    chart = events["chart"][0]
    assert chart["chart_type"] == "bar_line"
    assert chart["echarts_option"]["series"]

    interrupt = events["interrupt"][0]
    assert interrupt["type"] == "replenishment_confirm"
    assert interrupt["thread_id"] == "tenant:EAST:S001:store_manager:" + session_id
    draft = interrupt["draft"]
    assert draft["source_store_code"] == "S002"
    assert draft["target_store_code"] == "S001"
    assert draft["ingredient_code"] == "ING001"
    assert draft["quantity"] == 25.0

    done = events["done"][0]
    assert done["interrupted"] is True
    assert done["thread_id"] == interrupt["thread_id"]

    # ---- resume with approve & edited quantity ----
    resume = await api.post(
        "/api/v1/chat/resume",
        headers=headers,
        json={
            "session_id": session_id,
            "action": "approve",
            "comment": "同意紧急跨店调拨",
            "edited_quantity": 25.0,
        },
    )
    assert resume.status_code == 200
    assert resume.headers["x-accel-buffering"] == "no"
    resume_events = parse_sse(resume.text)
    resume_names = [name for name, _ in resume_events]
    assert "token" in resume_names
    resume_done = dict(resume_events)["done"]
    assert resume_done["interrupted"] is False

    async with fresh_env.factory() as db:
        rows = (
            await db.scalars(
                select(ReplenishmentRequest).where(
                    ReplenishmentRequest.target_store_code == "S001",
                    ReplenishmentRequest.ingredient_code == "ING001",
                )
            )
        ).all()
    assert len(rows) == 1
    created = rows[0]
    assert created.status == "pending"
    assert created.quantity == 25.0
    assert created.source_store_code == "S002"
    assert created.created_by == "林志远"


async def test_hitl_reject_does_not_write_request(fresh_env, hitl_agent, api):
    from backend.app.db.models import ReplenishmentRequest

    headers = await login_headers(api, "store_manager")
    session_id = "sess_hitl_reject"

    stream = await api.post(
        "/api/v1/chat/stream",
        headers=headers,
        json={"session_id": session_id, "message": "帮我排查肥牛损耗并找门店调拨25kg"},
    )
    assert stream.status_code == 200
    stream_events = dict(parse_sse(stream.text))
    assert stream_events["done"]["interrupted"] is True
    assert "interrupt" in stream_events

    resume = await api.post(
        "/api/v1/chat/resume",
        headers=headers,
        json={"session_id": session_id, "action": "reject", "comment": "暂不调拨"},
    )
    assert resume.status_code == 200
    resume_events = dict(parse_sse(resume.text))
    assert resume_events["done"]["interrupted"] is False

    async with fresh_env.factory() as db:
        rows = (
            await db.scalars(
                select(ReplenishmentRequest).where(
                    ReplenishmentRequest.target_store_code == "S001",
                    ReplenishmentRequest.ingredient_code == "ING001",
                )
            )
        ).all()
    assert rows == []


async def test_sse_heartbeat_and_done_frames(fresh_env, hitl_agent, api, monkeypatch):
    from backend.app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "SSE_HEARTBEAT_SECONDS", 0.15)
    hitl_agent.delay = 0.6  # keep the graph running long enough for heartbeats

    headers = await login_headers(api, "store_manager")
    response = await api.post(
        "/api/v1/chat/stream",
        headers=headers,
        json={"session_id": "sess_heartbeat", "message": "排查静安店肥牛损耗并调拨25kg"},
    )
    assert response.status_code == 200
    names = [name for name, _ in parse_sse(response.text)]
    assert "heartbeat" in names, names
    assert names[-1] == "done"
    assert names.count("done") == 1


async def test_concurrent_thread_lock_conflict_returns_409(fresh_env, api, monkeypatch):
    import backend.app.api.chat as chat_api

    monkeypatch.setattr(chat_api, "acquire_thread_lock", lambda thread_id, timeout=60: FakeAsyncLock(False))

    headers = await login_headers(api, "store_manager")
    response = await api.post(
        "/api/v1/chat/stream",
        headers=headers,
        json={"session_id": "sess_locked", "message": "查询今天营业额"},
    )
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "LOCK_CONFLICT"
    assert "上一轮" in detail["message"]
