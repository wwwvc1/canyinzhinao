"""Full-stack interactive browser E2E test suite using headless Microsoft Edge CDP.

Runs without Docker:
- Launches mcp_server (127.0.0.1:8001) + backend (127.0.0.1:8000) against a temporary
  shared SQLite database seeded via `init_db_and_seed()`, in-memory FakeAsyncRedis/Lock,
  LangGraph MemorySaver, and the real `.env` OpenAI-compatible LLM configuration.
- Launches Vite dev server (127.0.0.1:5173) proxying `/api` -> `127.0.0.1:8000`.
- Drives headless Microsoft Edge via Chrome DevTools Protocol (CDP) over websockets.
- Executes E2E-1 through E2E-4, saves screenshots, verifies zero JS/HTTP errors, and
  cleans up all temporary processes and files on exit.

Usage:
    uv run python tests/e2e/run_browser_e2e.py
"""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass, field
import fnmatch
import json
import logging
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from typing import Any

import httpx
import websockets

REPO_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = REPO_ROOT / "frontend"
SCREENSHOT_DIR = Path(
    r"C:\Users\wangchang\AppData\Roaming\orca\agy-sessions\6ef93edb345623e9bf505ca5b9d95c4e"
    r"\brain\d7c9c6be-fd5f-42dd-bb56-8e9b5bbee2d8\screenshots"
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("browser_e2e")


# ============================================================================
# Part 1: Embedded Docker-free backend + MCP server launcher (--serve-backend)
# ============================================================================


class FakeAsyncLock:
    """Lightweight asyncio-based drop-in replacement for redis.asyncio.lock.Lock."""

    def __init__(self, locks: dict[str, asyncio.Lock], name: str, timeout: int = 60, blocking: bool = False):
        self._locks = locks
        self._name = name
        self._blocking = blocking
        self._lock = locks.setdefault(name, asyncio.Lock())
        self._acquired = False

    async def acquire(self, blocking: bool | None = None) -> bool:
        use_blocking = self._blocking if blocking is None else blocking
        if not use_blocking and self._lock.locked():
            return False
        await self._lock.acquire()
        self._acquired = True
        return True

    async def release(self) -> None:
        if self._acquired and self._lock.locked():
            self._acquired = False
            self._lock.release()

    async def __aenter__(self):
        ok = await self.acquire()
        if not ok:
            raise RuntimeError(f"Lock {self._name} is already held")
        return self

    async def __aexit__(self, exc_type, exc, tb):
        await self.release()


class FakeAsyncRedis:
    """In-memory async Redis stub for pre-aggregation cache and thread locks."""

    def __init__(self) -> None:
        self._store: dict[str, str] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def get(self, key: str) -> str | None:
        return self._store.get(key)

    async def set(self, key: str, value: Any, ex: int | None = None) -> bool:
        self._store[key] = str(value)
        return True

    async def setex(self, key: str, time_s: int, value: Any) -> bool:
        self._store[key] = str(value)
        return True

    async def delete(self, *keys: str) -> int:
        deleted = 0
        for k in keys:
            if k in self._store:
                del self._store[k]
                deleted += 1
        return deleted

    async def scan_iter(self, match: str | None = None):
        for k in list(self._store.keys()):
            if match is None or fnmatch.fnmatch(k, match):
                yield k

    def lock(self, name: str, timeout: int = 60, blocking: bool = False) -> FakeAsyncLock:
        return FakeAsyncLock(self._locks, name=name, timeout=timeout, blocking=blocking)

    async def aclose(self) -> None:
        return None


def _configure_server_monkeypatches(db_path: Path):
    from langgraph.checkpoint.memory import MemorySaver
    from sqlalchemy import event
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    import backend.app.agent.graph as graph_mod
    import backend.app.db.session as backend_session_mod
    import backend.app.services.cache_service as cache_mod
    import mcp_server.db as mcp_db_mod
    import mcp_server.server as mcp_server_mod

    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    sqlite_url = f"sqlite+aiosqlite:///{db_path.as_posix()}"
    engine = create_async_engine(
        sqlite_url,
        connect_args={"check_same_thread": False},
        echo=False,
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    backend_session_mod._rw_engine = engine
    backend_session_mod._rw_session_factory = session_factory
    mcp_db_mod._ro_engine = engine
    mcp_db_mod._ro_session_factory = session_factory

    fake_redis = FakeAsyncRedis()
    cache_mod._redis_client = fake_redis
    mcp_server_mod.aioredis.from_url = lambda *args, **kwargs: fake_redis

    orig_init_graph = graph_mod.init_agent_graph

    async def _init_memory_graph(checkpointer=None):
        return await orig_init_graph(checkpointer=checkpointer or MemorySaver())

    graph_mod.init_agent_graph = _init_memory_graph
    return engine, fake_redis


async def _run_backend_and_mcp(db_path: Path) -> None:
    import uvicorn

    os.chdir(REPO_ROOT)
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))

    engine, _fake_redis = _configure_server_monkeypatches(db_path)

    import backend.app.agent.graph as graph_mod
    import backend.app.main as backend_main
    from backend.app.db.seed import init_db_and_seed
    from backend.app.services.cache_service import refresh_all_preaggregated_caches
    import mcp_server.server as mcp_server_mod

    backend_main.init_agent_graph = graph_mod.init_agent_graph

    logger.info("Seeding temporary SQLite database...")
    await init_db_and_seed()
    await refresh_all_preaggregated_caches()
    logger.info("Seed and pre-aggregation cache complete.")

    mcp_app = mcp_server_mod.mcp.streamable_http_app()
    api_app = backend_main.create_app()

    mcp_srv = uvicorn.Server(uvicorn.Config(mcp_app, host="127.0.0.1", port=8001, log_level="warning", lifespan="on"))
    api_srv = uvicorn.Server(uvicorn.Config(api_app, host="127.0.0.1", port=8000, log_level="warning", lifespan="on"))
    mcp_srv.install_signal_handlers = lambda: None
    api_srv.install_signal_handlers = lambda: None

    try:
        await asyncio.gather(mcp_srv.serve(), api_srv.serve())
    finally:
        await engine.dispose()


# ============================================================================
# Part 2: Headless Microsoft Edge CDP Driver
# ============================================================================


@dataclass
class BrowserErrorLog:
    js_exceptions: list[str] = field(default_factory=list)
    console_errors: list[str] = field(default_factory=list)
    http_errors: list[str] = field(default_factory=list)
    external_warnings: list[str] = field(default_factory=list)

    def assert_clean(self) -> None:
        problems: list[str] = []
        if self.js_exceptions:
            problems.append(f"JS exceptions ({len(self.js_exceptions)}): {self.js_exceptions}")
        if self.console_errors:
            problems.append(f"Console errors ({len(self.console_errors)}): {self.console_errors}")
        if self.http_errors:
            problems.append(f"Local HTTP >= 400 errors ({len(self.http_errors)}): {self.http_errors}")
        if problems:
            raise AssertionError("Browser runtime/network errors detected:\n" + "\n".join(problems))


class CDPClient:
    """Minimal async Chrome DevTools Protocol client over WebSocket."""

    def __init__(self, ws_url: str) -> None:
        self.ws_url = ws_url
        self.ws = None
        self._next_id = 1
        self._pending: dict[int, asyncio.Future] = {}
        self._reader_task: asyncio.Task | None = None
        self.errors = BrowserErrorLog()

    async def connect(self) -> None:
        self.ws = await websockets.connect(self.ws_url, max_size=50 * 1024 * 1024)
        self._reader_task = asyncio.create_task(self._reader_loop())
        await self.send("Page.enable")
        await self.send("Runtime.enable")
        await self.send("Log.enable")
        await self.send("Network.enable")
        await self.send("Emulation.setFocusEmulationEnabled", {"enabled": True})
        await self.send(
            "Emulation.setDeviceMetricsOverride",
            {"width": 1440, "height": 960, "deviceScaleFactor": 1, "mobile": False},
        )

    async def close(self) -> None:
        if self._reader_task:
            self._reader_task.cancel()
            try:
                await self._reader_task
            except asyncio.CancelledError:
                pass
        if self.ws:
            await self.ws.close()

    async def _reader_loop(self) -> None:
        assert self.ws is not None
        try:
            async for raw in self.ws:
                msg = json.loads(raw)
                if "id" in msg:
                    fut = self._pending.pop(msg["id"], None)
                    if fut and not fut.done():
                        if "error" in msg:
                            fut.set_exception(RuntimeError(f"CDP error: {msg['error']}"))
                        else:
                            fut.set_result(msg.get("result", {}))
                else:
                    self._handle_event(msg.get("method", ""), msg.get("params", {}))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(exc)

    def _handle_event(self, method: str, params: dict[str, Any]) -> None:
        if method == "Runtime.exceptionThrown":
            details = params.get("exceptionDetails", {})
            text = details.get("text", "Uncaught exception")
            exc_desc = (details.get("exception") or {}).get("description") or ""
            self.errors.js_exceptions.append(f"{text}: {exc_desc}".strip())
        elif method == "Log.entryAdded":
            entry = params.get("entry", {})
            if entry.get("level") == "error":
                url = entry.get("url", "")
                msg = f"{entry.get('source', '')} {entry.get('text', '')} ({url})"
                if "127.0.0.1" in url or "localhost" in url or not url.startswith("http"):
                    self.errors.console_errors.append(msg)
                else:
                    self.errors.external_warnings.append(msg)
        elif method == "Runtime.consoleAPICalled":
            if params.get("type") == "error":
                args = [str(a.get("value") or a.get("description") or "") for a in params.get("args", [])]
                self.errors.console_errors.append(" ".join(args))
        elif method == "Network.responseReceived":
            resp = params.get("response", {})
            status = int(resp.get("status", 0))
            url = str(resp.get("url", ""))
            if status >= 400:
                if "127.0.0.1" in url or "localhost" in url:
                    self.errors.http_errors.append(f"HTTP {status} {url}")
                else:
                    self.errors.external_warnings.append(f"External HTTP {status} {url}")

    async def send(self, method: str, params: dict[str, Any] | None = None, timeout: float = 30.0) -> dict[str, Any]:
        assert self.ws is not None
        cmd_id = self._next_id
        self._next_id += 1
        loop = asyncio.get_running_loop()
        fut: asyncio.Future = loop.create_future()
        self._pending[cmd_id] = fut
        await self.ws.send(json.dumps({"id": cmd_id, "method": method, "params": params or {}}))
        return await asyncio.wait_for(fut, timeout=timeout)

    async def navigate(self, url: str) -> None:
        await self.send("Page.navigate", {"url": url})
        await self.wait_for("document.readyState === 'complete'", timeout=30.0, desc="document ready")

    async def eval_js(self, expression: str, await_promise: bool = True) -> Any:
        res = await self.send(
            "Runtime.evaluate",
            {
                "expression": f"(() => {{ {expression} }})()",
                "returnByValue": True,
                "awaitPromise": await_promise,
            },
        )
        if "exceptionDetails" in res:
            details = res["exceptionDetails"]
            raise RuntimeError(f"JS eval exception: {details}")
        return res.get("result", {}).get("value")

    async def eval_expr(self, expr: str) -> Any:
        res = await self.send(
            "Runtime.evaluate",
            {"expression": expr, "returnByValue": True, "awaitPromise": True},
        )
        if "exceptionDetails" in res:
            raise RuntimeError(f"JS eval exception: {res['exceptionDetails']}")
        return res.get("result", {}).get("value")

    async def wait_for(self, predicate_expr: str, timeout: float = 30.0, interval: float = 0.25, desc: str = "") -> Any:
        deadline = time.monotonic() + timeout
        last_exc: Exception | None = None
        while time.monotonic() < deadline:
            try:
                val = await self.eval_expr(predicate_expr)
                if val:
                    return val
            except Exception as exc:
                last_exc = exc
            await asyncio.sleep(interval)
        raise TimeoutError(f"Timed out after {timeout}s waiting for: {desc or predicate_expr} (last_exc={last_exc})")

    async def click_point(self, x: float, y: float) -> None:
        await self.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
        await self.send("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1})
        await self.send("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1})

    async def click_element_js(self, find_js: str, desc: str) -> None:
        """Scroll target element into view instantly and click its center via real CDP mouse input."""
        scrolled = await self.eval_js(
            f"""
            const el = ({find_js});
            if (!el) return false;
            el.scrollIntoView({{ behavior: 'instant', block: 'center', inline: 'center' }});
            return true;
            """
        )
        if not scrolled:
            raise AssertionError(f"Element not found: {desc}")
        await asyncio.sleep(0.08)
        rect = await self.eval_js(
            f"""
            const el = ({find_js});
            if (!el) return null;
            const r = el.getBoundingClientRect();
            const x = r.left + r.width / 2;
            const y = r.top + r.height / 2;
            const hit = document.elementFromPoint(x, y);
            return {{
                x,
                y,
                w: r.width,
                h: r.height,
                disabled: !!el.disabled,
                containsHit: !!(hit && (el === hit || el.contains(hit))),
                hitTag: hit ? hit.tagName + '.' + (hit.className || '') : null,
            }};
            """
        )
        if not rect or rect["w"] <= 0 or rect["h"] <= 0:
            raise AssertionError(f"Element not clickable or missing: {desc} (rect={rect})")
        if rect["disabled"]:
            raise AssertionError(f"Element is disabled: {desc}")
        if not rect.get("containsHit"):
            logger.warning("Element %s center (%s, %s) hit %s instead of target", desc, rect["x"], rect["y"], rect.get("hitTag"))
        await self.click_point(rect["x"], rect["y"])

    async def select_role(self, role_value: str) -> None:
        await self.wait_for(
            "(() => { const s = document.querySelector('#role-select'); return s && !s.disabled; })()",
            timeout=20.0,
            desc="role-select enabled",
        )
        ok = await self.eval_js(
            f"""
            const sel = document.querySelector('#role-select');
            if (!sel) return false;
            const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;
            setter.call(sel, {json.dumps(role_value)});
            sel.dispatchEvent(new Event('change', {{ bubbles: true }}));
            return true;
            """
        )
        if not ok:
            raise AssertionError(f"Failed to set #role-select to {role_value}")
        # Wait for auth login + /me roundtrip to finish
        await self.wait_for(
            f"(() => {{ const s = document.querySelector('#role-select'); return s && s.value === {json.dumps(role_value)} && !s.disabled && !document.querySelector('.boot'); }})()",
            timeout=25.0,
            desc=f"role switched to {role_value}",
        )
        await asyncio.sleep(0.25)

    async def screenshot(self, filename: str) -> Path:
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        try:
            res = await self.send("Page.captureScreenshot", {"format": "png", "fromSurface": True}, timeout=15.0)
        except TimeoutError:
            await self.eval_js("document.body.style.transform = 'translateZ(0)'; void document.body.offsetHeight; document.body.style.transform = '';")
            res = await self.send("Page.captureScreenshot", {"format": "png", "optimizeForSpeed": True}, timeout=20.0)
        out_path = SCREENSHOT_DIR / filename
        out_path.write_bytes(base64.b64decode(res["data"]))
        logger.info("Saved screenshot: %s", out_path)
        return out_path


# ============================================================================
# Part 3: Process & Environment Helpers
# ============================================================================


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def find_edge_executable() -> Path:
    candidates = [
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    ]
    for c in candidates:
        if c.exists():
            return c
    which = shutil.which("msedge")
    if which:
        return Path(which)
    raise FileNotFoundError("Microsoft Edge (msedge.exe) not found on this machine.")


def kill_process_tree(proc: subprocess.Popen | None) -> None:
    if proc is None:
        return
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
            )
        else:
            proc.terminate()
            proc.wait(timeout=5)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


async def wait_http_ok(url: str, timeout: float = 45.0) -> None:
    deadline = time.monotonic() + timeout
    async with httpx.AsyncClient(timeout=2.0) as client:
        while time.monotonic() < deadline:
            try:
                r = await client.get(url)
                if r.status_code < 400:
                    return
            except Exception:
                pass
            await asyncio.sleep(0.3)
    raise TimeoutError(f"Service did not become ready in {timeout}s: {url}")


async def get_cdp_ws_url(cdp_port: int, timeout: float = 20.0) -> str:
    deadline = time.monotonic() + timeout
    async with httpx.AsyncClient(timeout=2.0) as client:
        while time.monotonic() < deadline:
            try:
                r = await client.get(f"http://127.0.0.1:{cdp_port}/json/list")
                if r.status_code == 200:
                    targets = r.json()
                    for t in targets:
                        if t.get("type") == "page" and t.get("webSocketDebuggerUrl"):
                            return t["webSocketDebuggerUrl"]
            except Exception:
                pass
            await asyncio.sleep(0.25)
    raise TimeoutError(f"Edge CDP endpoint did not expose a page target on port {cdp_port}")


# ============================================================================
# Part 4: E2E-1 through E2E-4 Scenarios
# ============================================================================


async def wait_chat_stream_done(cdp: CDPClient, timeout: float = 120.0) -> None:
    await cdp.wait_for(
        "document.querySelectorAll('.message.assistant').length > 0",
        timeout=30.0,
        desc="assistant message bubble appeared",
    )
    await cdp.wait_for(
        "!document.querySelector('.thinking') && !!document.querySelector(\"button[aria-label='发送消息']\")",
        timeout=timeout,
        desc="chat SSE stream finished",
    )
    await asyncio.sleep(0.35)


async def click_nav_tab(cdp: CDPClient, label_substr: str) -> None:
    await cdp.click_element_js(
        f"[...document.querySelectorAll('nav[aria-label=\"主要导航\"] button')].find(b => b.innerText.includes({json.dumps(label_substr)}))",
        f"nav tab {label_substr}",
    )
    await cdp.wait_for(
        f"(() => {{ const cur = document.querySelector('nav[aria-label=\"主要导航\"] button[aria-current=\"page\"]'); return cur && cur.innerText.includes({json.dumps(label_substr)}); }})()",
        timeout=15.0,
        desc=f"active tab {label_substr}",
    )


async def run_e2e_1(cdp: CDPClient) -> dict[str, Any]:
    t0 = time.perf_counter()
    logger.info("=== Starting E2E-1: Zero-Trust Role Isolation & HQ Multi-Store Chart ===")

    await cdp.navigate("http://127.0.0.1:5173")
    await cdp.wait_for(
        "(() => !document.querySelector('.boot') && document.querySelector('#role-select')?.value === 'store_manager' && document.body.innerText.includes('上海静安旗舰店'))()",
        timeout=30.0,
        desc="initial auto-login as store_manager",
    )

    # Open MCP Drawer for store_manager
    await cdp.click_element_js("document.querySelector(\"button[aria-label='零信任 MCP 权限透视']\")", "MCP drawer button")
    await cdp.wait_for("!!document.querySelector('dialog.drawer[open]')", timeout=10.0, desc="MCP drawer open")
    sm_counts = await cdp.eval_js(
        """
        const d = document.querySelector('dialog.drawer');
        return {
            visible: d.querySelectorAll('.capability:not(.blocked)').length,
            blocked: d.querySelectorAll('.capability.blocked').length,
            text: d.innerText
        };
        """
    )
    assert sm_counts["visible"] == 7, f"Expected 7 visible tools for store_manager, got {sm_counts}"
    assert sm_counts["blocked"] == 3, f"Expected 3 blocked tools for store_manager, got {sm_counts}"
    await cdp.click_element_js("document.querySelector(\"dialog.drawer button[aria-label='关闭弹窗']\")", "close MCP drawer")
    await cdp.wait_for("!document.querySelector('dialog.drawer[open]')", timeout=10.0, desc="MCP drawer closed")

    # Click scenario 01 as store_manager
    await cdp.click_element_js(
        "[...document.querySelectorAll('.scenario-card')].find(el => el.innerText.includes('01 / 零信任权限验证'))",
        "scenario 01 card (store_manager)",
    )
    await wait_chat_stream_done(cdp, timeout=90.0)
    sm_reply = await cdp.eval_js(
        """
        const msgs = [...document.querySelectorAll('.message.assistant .markdown')];
        return msgs.length ? msgs[msgs.length - 1].innerText : '';
        """
    )
    assert any(k in sm_reply for k in ("权限", "仅", "本店", "零信任", "无法", "受限", "隔离")), (
        f"Expected store_manager reply to mention permission/store-only restriction, got: {sm_reply[:300]}"
    )

    # Switch to hq_director
    await cdp.select_role("hq_director")
    await cdp.wait_for("document.querySelector('.workspace-meta')?.innerText.includes('全国总部')", timeout=15.0, desc="HQ workspace meta")

    await cdp.click_element_js("document.querySelector(\"button[aria-label='零信任 MCP 权限透视']\")", "MCP drawer button (HQ)")
    await cdp.wait_for("!!document.querySelector('dialog.drawer[open]')", timeout=10.0, desc="HQ MCP drawer open")
    hq_counts = await cdp.eval_js(
        """
        const d = document.querySelector('dialog.drawer');
        return {
            visible: d.querySelectorAll('.capability:not(.blocked)').length,
            blocked: d.querySelectorAll('.capability.blocked').length,
            allAllowedNote: d.innerText.includes('当前角色具有全部工具访问权限')
        };
        """
    )
    assert hq_counts["visible"] == 10, f"Expected 10 visible tools for hq_director, got {hq_counts}"
    assert hq_counts["blocked"] == 0, f"Expected 0 blocked tools for hq_director, got {hq_counts}"
    await cdp.click_element_js("document.querySelector(\"dialog.drawer button[aria-label='关闭弹窗']\")", "close HQ MCP drawer")
    await cdp.wait_for("!document.querySelector('dialog.drawer[open]')", timeout=10.0, desc="HQ MCP drawer closed")

    # Click scenario 01 as hq_director
    await cdp.click_element_js(
        "[...document.querySelectorAll('.scenario-card')].find(el => el.innerText.includes('01 / 零信任权限验证'))",
        "scenario 01 card (hq_director)",
    )
    await wait_chat_stream_done(cdp, timeout=90.0)

    chart_info = await cdp.wait_for(
        """
        (() => {
            const c = document.querySelector('.message.assistant .inline-chart .chart canvas');
            if (!c) return null;
            const r = c.getBoundingClientRect();
            if (r.width <= 0 || r.height <= 0) return null;
            c.closest('.inline-chart').scrollIntoView({ behavior: 'instant', block: 'center' });
            return { width: r.width, height: r.height, title: c.closest('.inline-chart').querySelector('h3')?.innerText || '' };
        })()
        """,
        timeout=20.0,
        desc="HQ multi-store ECharts canvas rendered",
    )
    await asyncio.sleep(0.6)
    shot = await cdp.screenshot("e2e_01_hq_chart.png")
    cdp.errors.assert_clean()

    return {
        "status": "passed",
        "duration_s": round(time.perf_counter() - t0, 2),
        "sm_visible_tools": sm_counts["visible"],
        "sm_blocked_tools": sm_counts["blocked"],
        "hq_visible_tools": hq_counts["visible"],
        "hq_blocked_tools": hq_counts["blocked"],
        "hq_chart": chart_info,
        "screenshot": str(shot),
    }


async def run_e2e_2(cdp: CDPClient) -> dict[str, Any]:
    t0 = time.perf_counter()
    logger.info("=== Starting E2E-2: Loss Attribution + HITL Replenishment + Region Manager Approval ===")

    await cdp.select_role("store_manager")
    await click_nav_tab(cdp, "异常损耗")

    await cdp.wait_for(
        "(() => { const cards = [...document.querySelectorAll('.loss-card')]; return cards.some(c => c.innerText.includes('谷饲肥牛') && c.innerText.includes('8.6%')); })()",
        timeout=20.0,
        desc="loss alert card for 谷饲肥牛 8.6%",
    )

    await cdp.click_element_js(
        """
        (() => {
            const card = [...document.querySelectorAll('.loss-card')].find(c => c.innerText.includes('谷饲肥牛'));
            return card ? card.querySelector('button.liquid-metal-primary') : null;
        })()
        """,
        "一键 AI 归因与补货 button",
    )

    await cdp.wait_for(
        "(() => { const cur = document.querySelector('nav[aria-label=\"主要导航\"] button[aria-current=\"page\"]'); return cur && cur.innerText.includes('AI 运营助手'); })()",
        timeout=15.0,
        desc="auto-navigated back to AI assistant tab",
    )

    await wait_chat_stream_done(cdp, timeout=120.0)

    hitl_info = await cdp.wait_for(
        """
        (() => {
            const conf = document.querySelector('.confirmation');
            if (!conf) return null;
            const qty = conf.querySelector('input[type="number"]')?.value || '';
            const hasCanvas = !!document.querySelector('.message.assistant .inline-chart .chart canvas');
            conf.scrollIntoView({ behavior: 'instant', block: 'center' });
            return { qty, title: conf.querySelector('h3')?.innerText || '', hasCanvas };
        })()
        """,
        timeout=20.0,
        desc="HITL confirmation card and chart rendered",
    )
    assert hitl_info["hasCanvas"], "Expected loss attribution ECharts canvas alongside HITL card"
    await asyncio.sleep(0.5)
    shot_hitl = await cdp.screenshot("e2e_02_hitl_card.png")

    # Click 确认提交
    await cdp.click_element_js(
        "[...document.querySelectorAll('.confirmation button')].find(b => b.innerText.includes('确认提交'))",
        "HITL 确认提交 button",
    )
    await wait_chat_stream_done(cdp, timeout=60.0)

    rep_no = await cdp.wait_for(
        """
        (() => {
            const texts = [...document.querySelectorAll('.message.assistant')].map(m => m.innerText).join('\\n');
            const m = texts.match(/REP-\\d{8}-[A-Z0-9]+/);
            return m ? m[0] : null;
        })()
        """,
        timeout=20.0,
        desc="new REP- replenishment request number in assistant response",
    )
    logger.info("Created replenishment request via HITL: %s", rep_no)

    # Switch to region_manager and approve
    await cdp.select_role("region_manager")
    await click_nav_tab(cdp, "异常损耗")

    await cdp.wait_for(
        f"(() => [...document.querySelectorAll('.request-list .request')].some(r => r.innerText.includes({json.dumps(rep_no)}) && r.innerText.includes('待审批')))()",
        timeout=20.0,
        desc=f"pending request {rep_no} visible to region_manager",
    )

    await cdp.click_element_js(
        f"""
        (() => {{
            const req = [...document.querySelectorAll('.request-list .request')].find(r => r.innerText.includes({json.dumps(rep_no)}));
            return req ? [...req.querySelectorAll('button')].find(b => b.innerText.includes('同意调拨')) : null;
        }})()
        """,
        f"同意调拨 button for {rep_no}",
    )

    await cdp.wait_for(
        f"(() => {{ const req = [...document.querySelectorAll('.request-list .request')].find(r => r.innerText.includes({json.dumps(rep_no)})); return req && req.innerText.includes('已通过'); }})()",
        timeout=20.0,
        desc=f"request {rep_no} status updated to 已通过",
    )
    await cdp.eval_js(
        f"""
        const req = [...document.querySelectorAll('.request-list .request')].find(r => r.innerText.includes({json.dumps(rep_no)}));
        if (req) req.scrollIntoView({{ behavior: 'instant', block: 'center' }});
        """
    )
    await asyncio.sleep(0.3)
    shot_approved = await cdp.screenshot("e2e_03_approved_replenishment.png")
    cdp.errors.assert_clean()

    return {
        "status": "passed",
        "duration_s": round(time.perf_counter() - t0, 2),
        "hitl_draft": hitl_info,
        "rep_no": rep_no,
        "screenshots": [str(shot_hitl), str(shot_approved)],
    }


async def run_e2e_3(cdp: CDPClient) -> dict[str, Any]:
    t0 = time.perf_counter()
    logger.info("=== Starting E2E-3: C-Client Order BOM Deduction -> B-Client AI Real-Time Query ===")

    await cdp.select_role("store_manager")
    await click_nav_tab(cdp, "C 端点餐演示")

    initial_state = await cdp.wait_for(
        """
        (() => {
            const card = document.querySelector('.member-card');
            const dish = [...document.querySelectorAll('.dish-list .dish')].find(d => d.innerText.includes('招牌鲜切肥牛锅'));
            if (!card || !dish) return null;
            const ct = card.innerText;
            const dt = dish.innerText;
            if (!ct.includes('2,480') || !dt.includes('今日已售 86 份')) return null;
            return { member: ct, dish: dt };
        })()
        """,
        timeout=20.0,
        desc="C-client initial member & dish sales",
    )
    assert "黑金会员" in initial_state["member"] and "林先生" in initial_state["member"]
    assert "360.00" in initial_state["member"], f"Expected ¥360.00 balance, got: {initial_state['member']}"

    # Click + twice for 招牌鲜切肥牛锅
    for click_idx in range(2):
        await cdp.click_element_js(
            "document.querySelector(\"button[aria-label='加入招牌鲜切肥牛锅']\")",
            f"add 招牌鲜切肥牛锅 #{click_idx + 1}",
        )
        await asyncio.sleep(0.15)

    cart_count = await cdp.eval_expr("document.querySelector('.cart-bag span')?.innerText?.trim()")
    assert cart_count == "2", f"Expected cart count 2, got {cart_count}"

    await cdp.click_element_js(
        "[...document.querySelectorAll('.cart-dock button')].find(b => b.innerText.includes('立即点餐'))",
        "立即点餐 button",
    )

    order_sync = await cdp.wait_for(
        """
        (() => {
            const box = document.querySelector('.order-result');
            if (!box) return null;
            const orderNo = box.querySelector('.order-number')?.innerText?.trim() || '';
            const text = box.innerText;
            if (!orderNo.startsWith('ORD-')) return null;
            const mRem = text.match(/谷饲肥牛\\s*剩余\\s*([0-9]+(?:\\.[0-9]+)?)\\s*kg/);
            return {
                orderNo,
                text,
                remainingKg: mRem ? mRem[1] : null,
                dishText: [...document.querySelectorAll('.dish-list .dish')].find(d => d.innerText.includes('招牌鲜切肥牛锅'))?.innerText || ''
            };
        })()
        """,
        timeout=20.0,
        desc="C-client order result & LIVE DATA SYNC panel",
    )
    assert "谷饲肥牛" in order_sync["text"] and "0.6 kg" in order_sync["text"], (
        f"Expected BOM deduction of 谷饲肥牛 0.6 kg, got: {order_sync['text']}"
    )
    assert "Redis 预聚合缓存已失效" in order_sync["text"], "Expected cache invalidation badge"
    assert "今日已售 88 份" in order_sync["dishText"], (
        f"Expected updated dish sales 88, got: {order_sync['dishText']}"
    )
    assert order_sync["remainingKg"] is not None, "Could not parse exact remaining_kg from order_result"

    await asyncio.sleep(0.3)
    shot_c = await cdp.screenshot("e2e_04_c_client_order_sync.png")

    # Click 切回 B 端 AI 验证最新数据
    await cdp.click_element_js(
        "document.querySelector('.order-result button.liquid-metal-primary')",
        "切回 B 端 AI 验证最新数据 button",
    )
    await cdp.wait_for(
        "(() => { const cur = document.querySelector('nav[aria-label=\"主要导航\"] button[aria-current=\"page\"]'); return cur && cur.innerText.includes('AI 运营助手'); })()",
        timeout=15.0,
        desc="switched back to AI assistant from C-client",
    )

    await wait_chat_stream_done(cdp, timeout=90.0)
    ai_reply = await cdp.eval_js(
        """
        const msgs = [...document.querySelectorAll('.message.assistant .markdown')];
        return msgs.length ? msgs[msgs.length - 1].innerText : '';
        """
    )
    rem_str = str(order_sync["remainingKg"])
    rem_variants = {rem_str}
    try:
        rem_f = float(rem_str)
        rem_variants.add(f"{rem_f:.1f}")
        rem_variants.add(f"{rem_f:g}")
    except ValueError:
        pass

    assert "88" in ai_reply, f"Expected AI reply to reflect latest sales 88, got: {ai_reply[:400]}"
    assert any(v in ai_reply for v in rem_variants), (
        f"Expected AI reply to contain updated stock {rem_variants}, got: {ai_reply[:400]}"
    )
    cdp.errors.assert_clean()

    return {
        "status": "passed",
        "duration_s": round(time.perf_counter() - t0, 2),
        "order_no": order_sync["orderNo"],
        "remaining_kg": order_sync["remainingKg"],
        "ai_reply_excerpt": ai_reply[:220],
        "screenshot": str(shot_c),
    }


async def run_e2e_4(cdp: CDPClient) -> dict[str, Any]:
    t0 = time.perf_counter()
    logger.info("=== Starting E2E-4: DingTalk/Feishu IM Modal + Dark Mode + Zero Errors ===")

    await cdp.click_element_js("document.querySelector(\"button[aria-label='钉钉和飞书机器人接入']\")", "IM integration modal button")
    await cdp.wait_for(
        """
        (() => {
            const pre = document.querySelector('dialog.modal .integration-status pre');
            return pre && pre.innerText.includes('dingtalk') && pre.innerText.includes('feishu');
        })()
        """,
        timeout=20.0,
        desc="IM integration status loaded",
    )

    await cdp.click_element_js(
        "[...document.querySelectorAll('dialog.modal button')].find(b => b.innerText.includes('发送并预览'))",
        "发送并预览 button",
    )

    im_preview = await cdp.wait_for(
        """
        (() => {
            const card = document.querySelector('dialog.modal .im-card');
            if (!card) return null;
            const jsonText = [...document.querySelectorAll('dialog.modal pre')].map(p => p.innerText).join('\\n');
            if (!jsonText.includes('actionCard')) return null;
            card.scrollIntoView({ behavior: 'instant', block: 'center' });
            return {
                header: card.querySelector('header')?.innerText || '',
                title: card.querySelector('h3')?.innerText || '',
                bodyLen: (card.querySelector('.markdown')?.innerText || '').trim().length
            };
        })()
        """,
        timeout=90.0,
        desc="IM ActionCard preview rendered",
    )
    assert im_preview["bodyLen"] > 10, f"Expected non-empty IM card markdown body, got {im_preview}"
    await asyncio.sleep(0.3)
    shot_im = await cdp.screenshot("e2e_05_im_modal_and_dark.png")

    await cdp.click_element_js("document.querySelector(\"dialog.modal button[aria-label='关闭弹窗']\")", "close IM modal")
    await cdp.wait_for("!document.querySelector('dialog.modal[open]')", timeout=10.0, desc="IM modal closed")

    # Toggle dark mode
    await cdp.click_element_js("document.querySelector(\"button[aria-label='切换暗色主题']\")", "dark mode toggle button")
    is_dark = await cdp.wait_for(
        "document.documentElement.classList.contains('dark')",
        timeout=10.0,
        desc="html.dark active",
    )
    assert is_dark is True
    await asyncio.sleep(0.35)
    shot_dark = await cdp.screenshot("e2e_06_dark_mode.png")

    cdp.errors.assert_clean()

    return {
        "status": "passed",
        "duration_s": round(time.perf_counter() - t0, 2),
        "im_preview": im_preview,
        "html_dark": True,
        "screenshots": [str(shot_im), str(shot_dark)],
    }


async def run_all() -> dict[str, Any]:
    tmp_dir = Path(tempfile.mkdtemp(prefix="catering_e2e_"))
    db_path = tmp_dir / "e2e_preview.db"
    edge_profile = tmp_dir / "edge_profile"
    edge_profile.mkdir(parents=True, exist_ok=True)
    cdp_port = find_free_port()
    edge_exe = find_edge_executable()

    backend_proc: subprocess.Popen | None = None
    vite_proc: subprocess.Popen | None = None
    edge_proc: subprocess.Popen | None = None
    cdp: CDPClient | None = None

    backend_log = tmp_dir / "backend.log"
    vite_log = tmp_dir / "vite.log"

    overall_t0 = time.perf_counter()
    try:
        # 1. Start MCP Server (8001) + Backend API (8000)
        logger.info("Launching MCP Server (8001) and FastAPI Backend (8000)...")
        with backend_log.open("wb") as bf:
            backend_proc = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), "--serve-backend", str(db_path)],
                cwd=str(REPO_ROOT),
                stdout=bf,
                stderr=subprocess.STDOUT,
            )

        await wait_http_ok("http://127.0.0.1:8001/health", timeout=45.0)
        await wait_http_ok("http://127.0.0.1:8000/health", timeout=45.0)
        logger.info("Backend (8000) & MCP Server (8001) are healthy.")

        # 2. Start Vite dev server (5173)
        logger.info("Launching Vite dev server (5173)...")
        npm_cmd = shutil.which("npm.cmd") or shutil.which("npm")
        if not npm_cmd:
            raise FileNotFoundError("npm.cmd not found in PATH")
        with vite_log.open("wb") as vf:
            vite_proc = subprocess.Popen(
                [npm_cmd, "run", "dev", "--", "--host", "127.0.0.1", "--port", "5173", "--strictPort"],
                cwd=str(FRONTEND_DIR),
                stdout=vf,
                stderr=subprocess.STDOUT,
            )
        await wait_http_ok("http://127.0.0.1:5173", timeout=45.0)
        logger.info("Frontend Vite dev server (5173) is healthy.")

        # 3. Start headless Microsoft Edge
        logger.info("Launching headless Microsoft Edge on CDP port %d...", cdp_port)
        edge_proc = subprocess.Popen(
            [
                str(edge_exe),
                "--headless=new",
                "--no-sandbox",
                f"--remote-debugging-port={cdp_port}",
                "--remote-allow-origins=*",
                f"--user-data-dir={edge_profile}",
                "--window-size=1440,960",
                "--no-first-run",
                "--no-default-browser-check",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        ws_url = await get_cdp_ws_url(cdp_port, timeout=25.0)
        cdp = CDPClient(ws_url)
        await cdp.connect()
        logger.info("Connected to Edge CDP successfully.")

        # 4. Run all 4 E2E scenarios sequentially
        results = {
            "E2E-1": await run_e2e_1(cdp),
            "E2E-2": await run_e2e_2(cdp),
            "E2E-3": await run_e2e_3(cdp),
            "E2E-4": await run_e2e_4(cdp),
        }
        results["summary"] = {
            "total_duration_s": round(time.perf_counter() - overall_t0, 2),
            "js_exceptions": len(cdp.errors.js_exceptions),
            "console_errors": len(cdp.errors.console_errors),
            "local_http_errors": len(cdp.errors.http_errors),
            "external_warnings": cdp.errors.external_warnings,
        }
        return results

    except Exception:
        if cdp is not None:
            try:
                diag = await cdp.eval_js(
                    """
                    return {
                        notice: document.querySelector('.notice')?.innerText || null,
                        hasConf: !!document.querySelector('.confirmation'),
                        confReasonLen: document.querySelector('.confirmation textarea')?.value?.length || 0,
                        confReason: document.querySelector('.confirmation textarea')?.value || '',
                        assistants: [...document.querySelectorAll('.message.assistant')].map(m => m.innerText.slice(0, 300)),
                    };
                    """
                )
                logger.error("Browser DOM diagnostics: %s", json.dumps(diag, ensure_ascii=False))
            except Exception as de:
                logger.error("Failed to collect DOM diagnostics: %s", de)
            logger.error("CDP errors: js=%s console=%s http=%s", cdp.errors.js_exceptions, cdp.errors.console_errors, cdp.errors.http_errors)
        if backend_log.exists():
            logger.error("Backend log tail:\n%s", backend_log.read_text(encoding="utf-8", errors="replace")[-2500:])
        if vite_log.exists():
            logger.error("Vite log tail:\n%s", vite_log.read_text(encoding="utf-8", errors="replace")[-1500:])
        raise
    finally:
        if cdp is not None:
            await cdp.close()
        kill_process_tree(edge_proc)
        kill_process_tree(vite_proc)
        kill_process_tree(backend_proc)
        await asyncio.sleep(0.5)
        shutil.rmtree(tmp_dir, ignore_errors=True)
        logger.info("Cleaned up temporary processes and workspace directory %s.", tmp_dir)


def main() -> None:
    if len(sys.argv) >= 3 and sys.argv[1] == "--serve-backend":
        asyncio.run(_run_backend_and_mcp(Path(sys.argv[2])))
        return

    results = asyncio.run(run_all())
    print("\n=== BROWSER E2E RESULTS ===")
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
