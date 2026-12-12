"""Shared pytest fixtures for the Round 3 full-stack automated test suite.

Everything is executed against an in-process aiosqlite database (seeded with the
real `init_db_and_seed` seed function) plus a fake async Redis. No Docker, MySQL
or Redis daemon is required and no real secret from `.env` / `apikey.txt` is ever
read, printed or asserted against.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import date, timedelta
import fnmatch
import json
import os
from pathlib import Path
import shutil
from types import SimpleNamespace
from typing import Any

# ---------------------------------------------------------------------------
# Deterministic, non-secret test configuration. These *override* .env values
# (environment variables take precedence over the dotenv file in pydantic-settings).
# ---------------------------------------------------------------------------
os.environ["JWT_SECRET_KEY"] = "test-jwt-secret-key-min-32-characters-000"
os.environ["MCP_CONTEXT_HMAC_SECRET"] = "test-hmac-secret-key-min-32-characters-000"
os.environ["LLM_API_KEY"] = ""
os.environ["LLM_FALLBACK_API_KEY"] = ""
os.environ["LLM_BASE_URL"] = "http://127.0.0.1:9/v1"
os.environ["LLM_FALLBACK_BASE_URL"] = "http://127.0.0.1:9/v1"
os.environ["REDIS_URL"] = "redis://127.0.0.1:6399/0"
os.environ["DINGTALK_APP_SECRET"] = ""
os.environ["DINGTALK_WEBHOOK_URL"] = ""
os.environ["FEISHU_VERIFICATION_TOKEN"] = ""
os.environ["FEISHU_ENCRYPT_KEY"] = ""
os.environ["FEISHU_APP_ID"] = ""
os.environ["FEISHU_APP_SECRET"] = ""
os.environ["SSE_HEARTBEAT_SECONDS"] = "15"

import httpx  # noqa: E402
import pytest  # noqa: E402
from langchain_core.messages import AIMessage, ToolMessage  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402

TEST_JWT_SECRET = os.environ["JWT_SECRET_KEY"]
TEST_HMAC_SECRET = os.environ["MCP_CONTEXT_HMAC_SECRET"]

FORBIDDEN_IDENTITY_KEYS = {
    "store_id",
    "store_code",
    "role",
    "user_id",
    "region_id",
    "region_code",
    "current_store_id",
    "current_store_code",
}


# ---------------------------------------------------------------------------
# Fake async Redis / lock (official redis.asyncio.Lock compatible surface)
# ---------------------------------------------------------------------------
class FakeAsyncLock:
    def __init__(self, acquired: bool = True) -> None:
        self._acquired = acquired
        self.released = False

    async def acquire(self) -> bool:
        return self._acquired

    async def release(self) -> None:
        self.released = True


class FakeAsyncRedis:
    """Minimal async Redis supporting the cache/lock surface used by the backend."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.force_lock_acquired: bool | None = True
        self.lock_instances: list[FakeAsyncLock] = []

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def setex(self, key: str, ttl: int, value: str) -> None:
        self.store[key] = value

    async def delete(self, *keys: str) -> None:
        for key in keys:
            self.store.pop(key, None)

    async def scan_iter(self, match: str | None = None):
        for key in list(self.store):
            if fnmatch.fnmatch(key, match or "*"):
                yield key

    def lock(self, name: str, timeout: int | None = None, blocking: bool | None = None) -> FakeAsyncLock:
        lock = FakeAsyncLock(True if self.force_lock_acquired is None else self.force_lock_acquired)
        self.lock_instances.append(lock)
        return lock

    async def aclose(self) -> None:
        return None


# ---------------------------------------------------------------------------
# Template DB built once per session via the real seed routine
# ---------------------------------------------------------------------------
async def _build_template_db(path: Path) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{path.as_posix()}")
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    import backend.app.db.session as backend_session
    import mcp_server.db as mcp_db

    backend_session._rw_engine = engine
    backend_session._rw_session_factory = factory
    mcp_db._ro_engine = engine
    mcp_db._ro_session_factory = factory

    from backend.app.db.seed import init_db_and_seed

    await init_db_and_seed()
    await engine.dispose()

    backend_session._rw_engine = None
    backend_session._rw_session_factory = None
    mcp_db._ro_engine = None
    mcp_db._ro_session_factory = None


@pytest.fixture(scope="session")
def db_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("template_db") / "catering_template.db"
    asyncio.run(_build_template_db(path))
    assert path.exists()
    return path


def _patch_db_globals(engine, factory) -> None:
    import backend.app.db.session as backend_session
    import mcp_server.db as mcp_db

    backend_session._rw_engine = engine
    backend_session._rw_session_factory = factory
    mcp_db._ro_engine = engine
    mcp_db._ro_session_factory = factory


def _reset_db_globals() -> None:
    import backend.app.db.session as backend_session
    import mcp_server.db as mcp_db

    backend_session._rw_engine = None
    backend_session._rw_session_factory = None
    mcp_db._ro_engine = None
    mcp_db._ro_session_factory = None


@pytest.fixture
async def fresh_env(db_template: Path, tmp_path: Path, monkeypatch):
    """Function-scoped isolated DB copy + fake Redis + clean graph globals."""
    db_path = tmp_path / "fresh.db"
    shutil.copyfile(db_template, db_path)

    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path.as_posix()}")
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    _patch_db_globals(engine, factory)

    import backend.app.services.cache_service as cache_service

    fake_redis = FakeAsyncRedis()
    monkeypatch.setattr(cache_service, "_redis_client", fake_redis)

    import backend.app.agent.graph as graph_mod

    graph_mod._compiled_graph = None
    graph_mod._redis_checkpointer = None

    try:
        yield SimpleNamespace(engine=engine, factory=factory, redis=fake_redis, db_path=db_path)
    finally:
        graph_mod._compiled_graph = None
        graph_mod._redis_checkpointer = None
        await engine.dispose()
        _reset_db_globals()


@pytest.fixture
async def api(fresh_env):
    """httpx AsyncClient bound to the FastAPI app through ASGI transport (no server)."""
    from backend.app.main import app

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


async def login_headers(api: httpx.AsyncClient, role: str) -> dict[str, str]:
    resp = await api.post("/api/v1/auth/demo-login", json={"role": role})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# MCP zero-trust helpers
# ---------------------------------------------------------------------------
def backend_user(role: str):
    from backend.app.core.security import DEMO_ACCOUNTS

    return DEMO_ACCOUNTS[role]


def mcp_user(role: str):
    from mcp_server.auth import MCPUserContext

    return MCPUserContext(**backend_user(role).model_dump())


def signed_context_headers(ctx_dict: dict[str, Any] | None = None, role: str | None = None) -> dict[str, str]:
    """Build a real HMAC-SHA256 signed bypass header pair (or a fake one)."""
    import base64
    import hashlib
    import hmac
    import time

    if ctx_dict is None:
        assert role is not None
        ctx_dict = {**backend_user(role).model_dump(), "ts": int(time.time())}
    encoded = base64.urlsafe_b64encode(
        json.dumps(ctx_dict, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")
    signature = hmac.new(TEST_HMAC_SECRET.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).hexdigest()
    return {"x-user-context": encoded, "x-context-signature": signature}


@asynccontextmanager
async def mcp_session(app, headers: dict[str, str], raise_app_exceptions: bool = True):
    """Open a real official MCP ClientSession over Streamable HTTP on the ASGI app."""
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=raise_app_exceptions)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver", headers=headers
    ) as http_client:
        async with streamable_http_client("http://testserver/mcp", http_client=http_client) as (
            read_stream,
            write_stream,
            _get_session_id,
        ):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                yield session


def tool_result_payload(result) -> dict[str, Any]:
    """Extract the JSON payload from an MCP CallToolResult."""
    text = "\n".join(block.text for block in result.content if getattr(block, "text", None))
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"text": text}


# ---------------------------------------------------------------------------
# Fake MCP tools backed by the *real* ZeroTrustFastMCP.call_tool implementation
# ---------------------------------------------------------------------------
class GatewayMCPTool:
    """LangGraph-facing tool shim that delegates to the real MCP server tool code."""

    def __init__(self, name: str, mcp_ctx) -> None:
        self.name = name
        self.description = f"fake gateway shim for {name}"
        self._mcp_ctx = mcp_ctx

    async def ainvoke(self, args: dict[str, Any], config=None, **kwargs):
        from mcp_server.auth import reset_current_user_context, set_current_user_context
        from mcp_server.server import mcp

        token = set_current_user_context(self._mcp_ctx)
        try:
            raw = await mcp.call_tool(self.name, args)
        finally:
            reset_current_user_context(token)

        if isinstance(raw, tuple):
            blocks = raw[0]
            texts = [getattr(block, "text", str(block)) for block in blocks]
            text = "\n".join(texts)
        else:
            text = str(raw)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {"text": text}


def make_fake_session_factory():
    from contextlib import asynccontextmanager

    from mcp_server.auth import ROLE_ALLOWED_TOOLS

    @asynccontextmanager
    async def fake_session(user_ctx):
        ctx = mcp_user(user_ctx.role)
        # keep identity fields from the actual token (role maps to demo account store)
        tools = [GatewayMCPTool(name, ctx) for name in ROLE_ALLOWED_TOOLS[user_ctx.role]]
        yield None, tools

    return fake_session


# ---------------------------------------------------------------------------
# Fake LLMs (deterministic, no network)
# ---------------------------------------------------------------------------
def _scenario_dates() -> tuple[str, str]:
    today = date.today()
    return (today - timedelta(days=2)).isoformat(), today.isoformat()


class ToolCallingFakeLLM:
    """Emits the loss-attribution + replenishment-sourcing tool call chain."""

    def __init__(self, delay: float = 0.0) -> None:
        self.delay = delay
        self.calls = 0

    async def ainvoke(self, messages):
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if any(isinstance(m, ToolMessage) for m in messages):
            return AIMessage(content="已完成门店经营分析与跨店补货确认，补货单已生成并进入待审批状态。")
        date_from, date_to = _scenario_dates()
        return AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "analyze_loss_attribution",
                    "args": {"date_from": date_from, "date_to": date_to, "ingredient_name": "谷饲肥牛"},
                    "id": "tc_loss",
                },
                {
                    "name": "find_replenishment_sources",
                    "args": {"ingredient_code": "ING001", "required_qty": 25},
                    "id": "tc_find",
                },
                {
                    "name": "create_replenishment_request",
                    "args": {
                        "source_store_code": "S002",
                        "ingredient_code": "ING001",
                        "quantity": 25,
                        "reason": "近3天损耗异常且库存低于安全水位",
                    },
                    "id": "tc_create",
                },
            ],
        )


class PlainFakeLLM:
    """Emits a plain final answer with no tool calls (used by IM integrations)."""

    async def ainvoke(self, messages):
        return AIMessage(content="已完成门店运营数据查询，当前经营状况稳定。")


# ---------------------------------------------------------------------------
# Compile graph with official MemorySaver and patch LLM + MCP session plumbing
# ---------------------------------------------------------------------------
def _install_agent_runtime(monkeypatch, llm):
    import backend.app.agent.graph as graph_mod
    import backend.app.api.chat as chat_api
    import backend.app.api.integrations as integrations_api
    from langgraph.checkpoint.memory import MemorySaver

    monkeypatch.setattr(graph_mod, "_build_chat_llm", lambda tools=None: llm)
    graph_mod._compiled_graph = graph_mod.build_state_graph().compile(checkpointer=MemorySaver())

    fake_session = make_fake_session_factory()
    monkeypatch.setattr(chat_api, "open_mcp_tools_session", fake_session)
    monkeypatch.setattr(integrations_api, "open_mcp_tools_session", fake_session)
    return graph_mod


@pytest.fixture
def hitl_agent(fresh_env, monkeypatch):
    llm = ToolCallingFakeLLM()
    _install_agent_runtime(monkeypatch, llm)
    yield llm


@pytest.fixture
def simple_agent(fresh_env, monkeypatch):
    llm = PlainFakeLLM()
    _install_agent_runtime(monkeypatch, llm)
    yield llm


# ---------------------------------------------------------------------------
# SSE parsing
# ---------------------------------------------------------------------------
def parse_sse(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
    text = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    events: list[tuple[str, dict[str, Any]]] = []
    for block in text.split("\n\n"):
        event_name = None
        data_lines: list[str] = []
        for line in block.split("\n"):
            if line.startswith("event:"):
                event_name = line[len("event:"):].strip()
            elif line.startswith("data:"):
                data_lines.append(line[len("data:"):].strip())
        if not event_name:
            continue
        payload_raw = "\n".join(data_lines)
        try:
            payload = json.loads(payload_raw) if payload_raw else {}
        except json.JSONDecodeError:
            payload = {"_raw": payload_raw}
        events.append((event_name, payload))
    return events
