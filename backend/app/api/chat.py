import asyncio
from datetime import datetime, timezone
import json
from typing import Any, Literal
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from langchain_core.messages import HumanMessage
from langgraph.types import Command
from pydantic import BaseModel, Field
from sqlalchemy import select
from sse_starlette.sse import EventSourceResponse

from backend.app.agent.charts import build_charts_from_tool_traces
from backend.app.agent.graph import get_agent_graph
from backend.app.agent.mcp_bridge import open_mcp_tools_session
from backend.app.api.deps import get_current_user
from backend.app.core.config import get_settings
from backend.app.core.security import UserContext, build_thread_id
from backend.app.db.models import ChatMessage, ChatSession
from backend.app.db.session import get_rw_session_factory
from backend.app.services.cache_service import acquire_thread_lock

router = APIRouter(prefix="/api/v1/chat", tags=["chat"])


class ChatStreamRequest(BaseModel):
    session_id: str = Field(default="sess_default_001", min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=4000)


class ChatResumeRequest(BaseModel):
    session_id: str = Field(default="sess_default_001", min_length=1, max_length=64)
    action: Literal["approve", "reject"]
    comment: str | None = Field(default=None, max_length=300)
    edited_quantity: float | None = Field(default=None, gt=0, le=500)


def _strip_raw_traces(traces: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "call_id": t.get("call_id"),
            "tool": t.get("tool"),
            "args": t.get("args"),
            "rows": t.get("rows", 0),
            "cached": t.get("cached", False),
            "duration_ms": t.get("duration_ms", 0),
            "summary": t.get("summary", ""),
        }
        for t in traces
    ]


async def _upsert_chat_session(
    user_ctx: UserContext,
    session_id: str,
    thread_id: str,
    title: str,
    has_pending_interrupt: bool = False,
    interrupt_payload: dict[str, Any] | None = None,
) -> None:
    factory = get_rw_session_factory()
    async with factory() as session:
        existing = await session.scalar(select(ChatSession).where(ChatSession.thread_id == thread_id))
        if existing is None:
            session.add(
                ChatSession(
                    session_id=session_id,
                    thread_id=thread_id,
                    user_id=user_ctx.user_id,
                    role=user_ctx.role,
                    store_code=user_ctx.store_code,
                    region_code=user_ctx.region_code,
                    title=title[:60],
                    has_pending_interrupt=has_pending_interrupt,
                    interrupt_payload=interrupt_payload,
                )
            )
        else:
            existing.has_pending_interrupt = has_pending_interrupt
            existing.interrupt_payload = interrupt_payload
            if title and existing.title in ("新会话", ""):
                existing.title = title[:60]
        await session.commit()


async def _save_chat_message(
    session_id: str,
    thread_id: str,
    role: Literal["user", "assistant"],
    content: str,
    tool_traces: list[dict[str, Any]] | None = None,
    charts: list[dict[str, Any]] | None = None,
    interrupt_data: dict[str, Any] | None = None,
) -> None:
    factory = get_rw_session_factory()
    async with factory() as session:
        session.add(
            ChatMessage(
                message_uid=f"msg_{uuid.uuid4().hex[:12]}",
                session_id=session_id,
                thread_id=thread_id,
                role=role,
                content=content,
                tool_traces=_strip_raw_traces(tool_traces or []),
                charts=charts or [],
                interrupt=interrupt_data,
            )
        )
        await session.commit()


async def _run_graph_sse(
    user_ctx: UserContext,
    session_id: str,
    thread_id: str,
    graph_input: Any,
    lock,
    is_resume: bool = False,
    user_message_text: str | None = None,
):
    """Execute LangGraph workflow and push standardized SSE events with 15s heartbeat & explicit done."""
    settings = get_settings()
    queue: asyncio.Queue[tuple[str, dict[str, Any]] | None] = asyncio.Queue()
    interrupted_flag = False

    async def heartbeat_loop():
        while True:
            await asyncio.sleep(settings.SSE_HEARTBEAT_SECONDS)
            await queue.put(
                ("heartbeat", {"ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
            )

    async def graph_worker():
        nonlocal interrupted_flag
        try:
            if not is_resume and user_message_text:
                await _upsert_chat_session(user_ctx, session_id, thread_id, user_message_text)
                await _save_chat_message(session_id, thread_id, "user", user_message_text)

            await queue.put(
                ("thinking", {"step": "load_context", "message": "正在注入零信任身份上下文并加载权限内 MCP 工具..."})
            )

            graph = await get_agent_graph()
            async with open_mcp_tools_session(user_ctx) as (_mcp_session, mcp_tools):
                config = {
                    "configurable": {
                        "thread_id": thread_id,
                        "mcp_tools": mcp_tools,
                    }
                }
                collected_traces: list[dict[str, Any]] = []
                collected_charts: list[dict[str, Any]] = []
                final_answer = ""
                interrupt_payload: dict[str, Any] | None = None

                async for update in graph.astream(graph_input, config=config, stream_mode="updates"):
                    for node_name, payload in update.items():
                        if node_name == "classify_intent":
                            await queue.put(
                                ("thinking", {"step": "classify_intent", "message": f"正在解析意图（{payload.get('intent', 'data_query')}）并规划工具调用..."})
                            )
                        elif node_name == "agent_reasoning":
                            msgs = payload.get("messages", [])
                            if msgs:
                                last_ai = msgs[-1]
                                tcs = getattr(last_ai, "tool_calls", []) or []
                                for tc in tcs:
                                    await queue.put(
                                        (
                                            "tool_call",
                                            {
                                                "call_id": tc.get("id") or f"tc_{uuid.uuid4().hex[:8]}",
                                                "tool": tc.get("name"),
                                                "args": tc.get("args", {}),
                                                "injected_context": {
                                                    "role": user_ctx.role,
                                                    "store_code": user_ctx.store_code,
                                                    "region_code": user_ctx.region_code,
                                                },
                                            },
                                        )
                                    )
                        elif node_name == "execute_mcp_tools":
                            traces = payload.get("tool_traces", [])
                            new_traces = traces[len(collected_traces) :]
                            collected_traces = traces
                            for tr in new_traces:
                                await queue.put(
                                    (
                                        "tool_result",
                                        {
                                            "call_id": tr["call_id"],
                                            "tool": tr["tool"],
                                            "rows": tr["rows"],
                                            "cached": tr["cached"],
                                            "duration_ms": tr["duration_ms"],
                                            "summary": tr["summary"],
                                        },
                                    )
                                )
                        elif node_name == "__interrupt__":
                            interrupted_flag = True
                            raw_int = payload[0] if isinstance(payload, (list, tuple)) and payload else payload
                            interrupt_payload = getattr(raw_int, "value", raw_int)
                            collected_charts = build_charts_from_tool_traces(collected_traces)
                            for ch in collected_charts:
                                await queue.put(("chart", ch))
                            await _upsert_chat_session(
                                user_ctx,
                                session_id,
                                thread_id,
                                user_message_text or "跨店补货确认",
                                has_pending_interrupt=True,
                                interrupt_payload=interrupt_payload,
                            )
                            await _save_chat_message(
                                session_id,
                                thread_id,
                                "assistant",
                                "已为您生成跨店补货确认草案，请在下方确认卡片中核对并提交审批。",
                                tool_traces=collected_traces,
                                charts=collected_charts,
                                interrupt_data=interrupt_payload,
                            )
                            await queue.put(("interrupt", interrupt_payload))
                        elif node_name == "execute_write_action":
                            await queue.put(
                                ("thinking", {"step": "execute_write_action", "message": "已收到人工确认，正在落库更新并刷新门店 Redis 缓存..."})
                            )
                        elif node_name == "chart_builder":
                            charts = payload.get("charts", [])
                            collected_charts = charts
                            for ch in charts:
                                await queue.put(("chart", ch))
                        elif node_name == "finalize_response":
                            final_answer = payload.get("final_answer", "")
                            # Stream markdown answer smoothly in token deltas
                            chunk_size = 18
                            for i in range(0, len(final_answer), chunk_size):
                                await queue.put(("token", {"delta": final_answer[i : i + chunk_size]}))
                                await asyncio.sleep(0.01)

                if not interrupted_flag:
                    await _upsert_chat_session(
                        user_ctx,
                        session_id,
                        thread_id,
                        user_message_text or "门店运营分析",
                        has_pending_interrupt=False,
                        interrupt_payload=None,
                    )
                    if final_answer or collected_charts:
                        await _save_chat_message(
                            session_id,
                            thread_id,
                            "assistant",
                            final_answer,
                            tool_traces=collected_traces,
                            charts=collected_charts,
                            interrupt_data=None,
                        )

        except Exception as exc:
            await queue.put(("error", {"code": "AGENT_ERROR", "message": str(exc)}))
        finally:
            await queue.put(
                (
                    "done",
                    {
                        "session_id": session_id,
                        "thread_id": thread_id,
                        "interrupted": interrupted_flag,
                        "finished_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    },
                )
            )
            await queue.put(None)

    hb_task = asyncio.create_task(heartbeat_loop())
    worker_task = asyncio.create_task(graph_worker())
    try:
        while True:
            item = await queue.get()
            if item is None:
                break
            evt_name, data_obj = item
            yield {"event": evt_name, "data": json.dumps(data_obj, ensure_ascii=False)}
    finally:
        hb_task.cancel()
        if not worker_task.done():
            worker_task.cancel()
        try:
            await lock.release()
        except Exception:
            pass


@router.post("/stream")
async def chat_stream(req: ChatStreamRequest, user_ctx: UserContext = Depends(get_current_user)):
    """Stream LangGraph + MCP agent execution over SSE with Redis distributed lock protection."""
    thread_id = build_thread_id(user_ctx, req.session_id)
    lock = acquire_thread_lock(thread_id, timeout=60)
    acquired = await lock.acquire()
    if not acquired:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "LOCK_CONFLICT",
                "message": "上一轮智能分析仍在执行中，请稍候完成后再发送。",
            },
        )

    graph_input = {
        "messages": [HumanMessage(content=req.message)],
        "user_context": user_ctx.model_dump(),
        "session_id": req.session_id,
        "thread_id": thread_id,
    }
    return EventSourceResponse(
        _run_graph_sse(
            user_ctx=user_ctx,
            session_id=req.session_id,
            thread_id=thread_id,
            graph_input=graph_input,
            lock=lock,
            is_resume=False,
            user_message_text=req.message,
        ),
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )


@router.post("/resume")
async def chat_resume(req: ChatResumeRequest, user_ctx: UserContext = Depends(get_current_user)):
    """Resume an interrupted LangGraph HITL flow via Command(resume=...) over SSE."""
    thread_id = build_thread_id(user_ctx, req.session_id)
    lock = acquire_thread_lock(thread_id, timeout=60)
    acquired = await lock.acquire()
    if not acquired:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "LOCK_CONFLICT",
                "message": "上一轮智能分析仍在执行中，请稍候完成后再操作。",
            },
        )

    resume_payload = {
        "action": req.action,
        "comment": req.comment,
        "edited_quantity": req.edited_quantity,
    }
    return EventSourceResponse(
        _run_graph_sse(
            user_ctx=user_ctx,
            session_id=req.session_id,
            thread_id=thread_id,
            graph_input=Command(resume=resume_payload),
            lock=lock,
            is_resume=True,
        ),
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-cache"},
    )


@router.get("/sessions")
async def list_chat_sessions(user_ctx: UserContext = Depends(get_current_user)):
    """List conversation sessions strictly isolated by user_id + role + store + region."""
    factory = get_rw_session_factory()
    async with factory() as session:
        rows = (
            await session.scalars(
                select(ChatSession)
                .where(
                    ChatSession.user_id == user_ctx.user_id,
                    ChatSession.role == user_ctx.role,
                    ChatSession.store_code == user_ctx.store_code,
                    ChatSession.region_code == user_ctx.region_code,
                )
                .order_by(ChatSession.updated_at.desc())
                .limit(30)
            )
        ).all()
        return {
            "sessions": [
                {
                    "session_id": r.session_id,
                    "title": r.title,
                    "updated_at": r.updated_at.isoformat() + "Z",
                    "has_pending_interrupt": r.has_pending_interrupt,
                }
                for r in rows
            ]
        }


@router.get("/sessions/{session_id}/history")
async def get_chat_history(session_id: str, user_ctx: UserContext = Depends(get_current_user)):
    """Fetch isolated conversation message history for the authenticated role's thread."""
    thread_id = build_thread_id(user_ctx, session_id)
    factory = get_rw_session_factory()
    async with factory() as session:
        rows = (
            await session.scalars(
                select(ChatMessage)
                .where(ChatMessage.thread_id == thread_id)
                .order_by(ChatMessage.id.asc())
                .limit(200)
            )
        ).all()
        return {
            "session_id": session_id,
            "messages": [
                {
                    "id": r.message_uid,
                    "role": r.role,
                    "content": r.content,
                    "tool_traces": r.tool_traces,
                    "charts": r.charts,
                    "interrupt": r.interrupt,
                    "created_at": r.created_at.isoformat() + "Z",
                }
                for r in rows
            ],
        }
