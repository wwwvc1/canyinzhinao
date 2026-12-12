import base64
import hashlib
import hmac
from typing import Any, Literal
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from langchain_core.messages import HumanMessage
from pydantic import BaseModel, Field

from backend.app.agent.graph import get_agent_graph
from backend.app.agent.mcp_bridge import open_mcp_tools_session
from backend.app.api.deps import get_current_user
from backend.app.core.config import get_settings
from backend.app.core.security import DEMO_ACCOUNTS, UserContext, build_thread_id

router = APIRouter(prefix="/api/v1/integrations", tags=["integrations"])


class MockIMRequest(BaseModel):
    channel: Literal["dingtalk", "feishu"]
    message: str = Field(min_length=1, max_length=1000)


def _verify_dingtalk_signature(timestamp: str | None, sign: str | None, secret: str) -> bool:
    if not secret:
        return True
    if not timestamp or not sign:
        return False
    string_to_sign = f"{timestamp}\n{secret}"
    hmac_code = hmac.new(secret.encode("utf-8"), string_to_sign.encode("utf-8"), hashlib.sha256).digest()
    expected = base64.b64encode(hmac_code).decode("utf-8")
    return hmac.compare_digest(expected, sign)


async def _run_im_turn(user_ctx: UserContext, channel: str, message: str) -> dict[str, Any]:
    """Reuse the exact LangGraph + zero-trust MCP pipeline for DingTalk/Feishu IM bots."""
    session_id = f"im_{channel}_{uuid.uuid4().hex[:8]}"
    thread_id = build_thread_id(user_ctx, session_id)
    graph = await get_agent_graph()

    async with open_mcp_tools_session(user_ctx) as (_mcp_session, mcp_tools):
        config = {"configurable": {"thread_id": thread_id, "mcp_tools": mcp_tools}}
        result = await graph.ainvoke(
            {
                "messages": [HumanMessage(content=message)],
                "user_context": user_ctx.model_dump(),
                "session_id": session_id,
                "thread_id": thread_id,
            },
            config=config,
        )
    answer = result.get("final_answer") or "已完成运营数据查询。"
    traces = result.get("tool_traces", [])
    tools_used = [t.get("tool") for t in traces]
    return {
        "answer": answer,
        "tools_used": tools_used,
        "charts": result.get("charts", []),
        "thread_id": thread_id,
    }


def _format_dingtalk_card(user_ctx: UserContext, outcome: dict[str, Any]) -> dict[str, Any]:
    tools_text = "、".join(outcome["tools_used"]) if outcome["tools_used"] else "直接推理"
    return {
        "msgtype": "actionCard",
        "actionCard": {
            "title": f"餐饮智脑 AI · {user_ctx.store_name}",
            "text": f"#### 餐饮智脑运营简报（{user_ctx.display_name}）\n\n{outcome['answer']}\n\n---\n> 零信任 MCP 工具：`{tools_text}`",
            "btnOrientation": "1",
            "singleTitle": "打开运营工作台",
            "singleURL": "http://127.0.0.1:8080/",
        },
        "meta": {
            "channel": "dingtalk",
            "thread_id": outcome["thread_id"],
            "tools_used": outcome["tools_used"],
        },
    }


def _format_feishu_card(user_ctx: UserContext, outcome: dict[str, Any]) -> dict[str, Any]:
    tools_text = "、".join(outcome["tools_used"]) if outcome["tools_used"] else "直接推理"
    return {
        "msg_type": "interactive",
        "card": {
            "config": {"wide_screen_mode": True},
            "header": {
                "template": "orange",
                "title": {"tag": "plain_text", "content": f"餐饮智脑 AI · {user_ctx.store_name}"},
            },
            "elements": [
                {"tag": "markdown", "content": outcome["answer"]},
                {"tag": "note", "elements": [{"tag": "plain_text", "content": f"零信任 MCP 工具: {tools_text}"}]},
            ],
        },
        "meta": {
            "channel": "feishu",
            "thread_id": outcome["thread_id"],
            "tools_used": outcome["tools_used"],
        },
    }


@router.get("/status")
async def integration_status():
    """Return DingTalk & Feishu configuration readiness and webhook instructions."""
    settings = get_settings()
    return {
        "dingtalk": {
            "configured": bool(settings.DINGTALK_APP_SECRET or settings.DINGTALK_WEBHOOK_URL),
            "webhook_endpoint": "/api/v1/integrations/dingtalk/webhook",
            "signature_spec": "Header: timestamp + sign (Base64(HmacSHA256(timestamp + '\\n' + secret)))",
            "required_env_keys": ["DINGTALK_APP_SECRET", "DINGTALK_WEBHOOK_URL"],
        },
        "feishu": {
            "configured": bool(settings.FEISHU_VERIFICATION_TOKEN or settings.FEISHU_APP_ID),
            "webhook_endpoint": "/api/v1/integrations/feishu/events",
            "verification_spec": "Supports url_verification challenge & verification token check",
            "required_env_keys": [
                "FEISHU_VERIFICATION_TOKEN",
                "FEISHU_ENCRYPT_KEY",
                "FEISHU_APP_ID",
                "FEISHU_APP_SECRET",
            ],
        },
    }


@router.post("/dingtalk/webhook")
async def dingtalk_webhook(
    request: Request,
    timestamp: str | None = Header(default=None),
    sign: str | None = Header(default=None),
):
    """Reserved DingTalk robot callback verifying HmacSHA256 and returning ActionCard JSON."""
    settings = get_settings()
    if not _verify_dingtalk_signature(timestamp, sign, settings.DINGTALK_APP_SECRET):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid DingTalk HmacSHA256 signature")

    payload = await request.json()
    text_msg = (payload.get("text") or {}).get("content") or payload.get("message") or "查询今天门店经营概况"
    user_ctx = DEMO_ACCOUNTS["store_manager"]
    outcome = await _run_im_turn(user_ctx, "dingtalk", str(text_msg).strip())
    return _format_dingtalk_card(user_ctx, outcome)


@router.post("/feishu/events")
async def feishu_events(request: Request):
    """Reserved Feishu event callback supporting url_verification challenge & interactive cards."""
    settings = get_settings()
    payload = await request.json()

    if payload.get("type") == "url_verification":
        if settings.FEISHU_VERIFICATION_TOKEN and payload.get("token") != settings.FEISHU_VERIFICATION_TOKEN:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid Feishu verification token")
        return {"challenge": payload.get("challenge", "")}

    header = payload.get("header") or {}
    if settings.FEISHU_VERIFICATION_TOKEN and header.get("token") != settings.FEISHU_VERIFICATION_TOKEN:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid Feishu event token")

    event = payload.get("event") or {}
    raw_content = (event.get("message") or {}).get("content") or payload.get("message") or "查询今天门店经营概况"
    user_ctx = DEMO_ACCOUNTS["store_manager"]
    outcome = await _run_im_turn(user_ctx, "feishu", str(raw_content).strip())
    return _format_feishu_card(user_ctx, outcome)


@router.post("/mock-im/send")
async def mock_im_send(req: MockIMRequest, user_ctx: UserContext = Depends(get_current_user)):
    """Simulate DingTalk/Feishu robot query locally using the authenticated user's zero-trust role."""
    outcome = await _run_im_turn(user_ctx, req.channel, req.message)
    if req.channel == "dingtalk":
        return _format_dingtalk_card(user_ctx, outcome)
    return _format_feishu_card(user_ctx, outcome)
