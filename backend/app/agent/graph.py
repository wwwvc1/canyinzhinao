from datetime import date, datetime, timedelta
import json
import time
from typing import Any
import uuid

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.redis.aio import AsyncRedisSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from sqlalchemy import select

from backend.app.agent.charts import build_charts_from_tool_traces
from backend.app.agent.state import AgentState
from backend.app.core.config import get_settings
from backend.app.db.models import ReplenishmentRequest, StoreInventory
from backend.app.db.session import get_rw_session_factory
from backend.app.services.cache_service import invalidate_store_caches


def _build_chat_llm(tools: list[Any] | None = None):
    """Build official ChatOpenAI with optional automatic fallback to LLM_FALLBACK_*."""
    settings = get_settings()
    primary = ChatOpenAI(
        api_key=settings.LLM_API_KEY or "missing-key",
        base_url=settings.LLM_BASE_URL,
        model=settings.LLM_MODEL,
        temperature=settings.LLM_TEMPERATURE,
        streaming=True,
        timeout=60,
        max_retries=1,
    )
    primary_bound = primary.bind_tools(tools) if tools else primary

    if settings.LLM_FALLBACK_API_KEY:
        fallback = ChatOpenAI(
            api_key=settings.LLM_FALLBACK_API_KEY,
            base_url=settings.LLM_FALLBACK_BASE_URL,
            model=settings.LLM_FALLBACK_MODEL,
            temperature=settings.LLM_TEMPERATURE,
            streaming=True,
            timeout=60,
            max_retries=1,
        )
        fallback_bound = fallback.bind_tools(tools) if tools else fallback
        return primary_bound.with_fallbacks([fallback_bound])

    return primary_bound


def _parse_tool_output(raw: Any) -> Any:
    """Normalize MCP tool output (string JSON or content block list) into Python dict/str."""
    if isinstance(raw, list):
        texts = []
        for item in raw:
            if isinstance(item, dict) and "text" in item:
                texts.append(str(item["text"]))
            else:
                texts.append(str(item))
        raw = "\n".join(texts)
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {"text": raw}
    return raw


def _summarize_tool_result(tool_name: str, parsed: Any) -> tuple[int, str]:
    if not isinstance(parsed, dict):
        return 1, str(parsed)[:120]
    if "error" in parsed:
        return 0, str(parsed.get("message") or parsed["error"])[:120]
    if tool_name == "analyze_loss_attribution":
        s = parsed.get("summary", {})
        return int(parsed.get("row_count", 0)), (
            f"实际损耗率 {s.get('actual_loss_rate_pct', 0)}%（基准 {s.get('baseline_loss_rate_pct', 0)}%），"
            f"超额损耗 {s.get('excess_loss_qty', 0)}kg"
        )
    if tool_name == "find_replenishment_sources":
        cands = parsed.get("candidates", [])
        top = cands[0] if cands else None
        if top:
            return len(cands), (
                f"推荐 {top['source_store_name']}（可调 {top['transferable_qty']}kg，距 {top['estimated_distance_km']}km）"
            )
        return 0, "暂无满足调拨需求的盈余门店"
    if tool_name == "query_store_revenue":
        return int(parsed.get("row_count", 0)), (
            f"总营收 ¥{parsed.get('total_revenue', 0):,.2f}，总订单 {parsed.get('total_orders', 0)} 单"
        )
    if tool_name == "query_dish_sales_ranking":
        items = parsed.get("items", [])
        top = items[0]["dish_name"] if items else "无"
        return len(items), f"返回 {len(items)} 道菜品，Top1：{top}"
    if tool_name == "query_inventory_status":
        return int(parsed.get("row_count", 0)), f"返回 {parsed.get('row_count', 0)} 条库存记录"
    if tool_name == "query_multi_store_comparison":
        return int(parsed.get("row_count", 0)), f"完成 {parsed.get('row_count', 0)} 家门店横向对比"
    if tool_name == "compare_metrics":
        mode = parsed.get("mode")
        if mode == "period_compare":
            rev_d = parsed.get("deltas", {}).get("revenue", {})
            pct = rev_d.get("delta_pct")
            pct_str = f"{pct:+.1f}%" if pct is not None else "基期为0"
            return int(parsed.get("row_count", 0)), f"完成 A/B 双周期对比：营收变化 {pct_str}"
        if mode == "store_pk":
            stores = parsed.get("stores", [])
            names = " vs ".join(s.get("store_name", "") for s in stores[:3])
            return len(stores), f"完成 {len(stores)} 店深度 PK：{names}"
    if tool_name == "query_hq_region_overview":
        regions = parsed.get("regions", [])
        return len(regions), f"全国 {len(regions)} 个大区总营收 ¥{parsed.get('total_revenue', 0):,.2f}"
    if tool_name in ("create_replenishment_request", "approve_replenishment_request"):
        draft = parsed.get("draft", {})
        return 1, f"已生成人工确认草案：{draft.get('ingredient_name', '')} {draft.get('quantity', '')}{draft.get('unit', '')}"
    return 1, json.dumps(parsed, ensure_ascii=False)[:120]


async def load_context_node(state: AgentState) -> dict[str, Any]:
    """Reset per-turn transient execution fields while preserving conversation history."""
    return {
        "tool_traces": [],
        "charts": [],
        "pending_draft": None,
        "hitl_decision": None,
        "write_result": None,
        "final_answer": "",
        "step_count": 0,
    }


async def classify_intent_node(state: AgentState) -> dict[str, Any]:
    """Classify latest user query intent for telemetry and structured routing."""
    last_human = ""
    for msg in reversed(state.get("messages", [])):
        if isinstance(msg, HumanMessage):
            last_human = str(msg.content)
            break

    intent = "data_query"
    if any(k in last_human for k in ["审批", "批准", "驳回", "通过补货"]):
        intent = "approval"
    elif any(k in last_human for k in ["损耗", "调拨", "补货", "缺货", "库存"]):
        intent = "loss_replenishment"
    elif any(k in last_human for k in ["对比", "PK", "pk", "环比", "同比", "昨天", "上周期", "全国", "北京", "大区", "各门店"]):
        intent = "store_comparison"
    elif len(last_human) < 8 and not any(k in last_human for k in ["卖", "营收", "多少", "库存", "肥牛"]):
        intent = "general_qa"

    return {"intent": intent}


def _build_system_prompt(user_ctx: dict[str, Any], tool_names: list[str]) -> str:
    now_dt = datetime.now()
    today = now_dt.date()
    week_ago = today - timedelta(days=6)
    three_days_ago = today - timedelta(days=2)
    return (
        "你是「餐饮智脑 AI」，连锁餐饮门店运营智能分析与协同助手。\n"
        f"当前时间：{now_dt.strftime('%Y-%m-%d %H:%M:%S')}（今日：{today.isoformat()}；"
        f"最近3天范围：{three_days_ago.isoformat()} ~ {today.isoformat()}；"
        f"最近7天范围：{week_ago.isoformat()} ~ {today.isoformat()}）。\n"
        f"当前登录身份：{user_ctx.get('display_name')}（{user_ctx.get('title')}），"
        f"角色=`{user_ctx.get('role')}`，管辖门店=`{user_ctx.get('store_code')}`（{user_ctx.get('store_name')}），"
        f"大区=`{user_ctx.get('region_code')}`（{user_ctx.get('region_name')}）。\n"
        f"当前角色经零信任动态过滤后可用的 MCP 工具：{', '.join(tool_names)}。\n\n"
        "【核心行为准则】\n"
        "1. 【实时查询铁律 — 严禁复用历史旧数】门店营业额、菜品销量、食材库存、损耗、会员资产与补货状态随时会因 C 端新下单或审批而实时变动。"
        "每一轮只要用户询问任何经营、销量、库存、营收、损耗或会员数字，无论前面几轮对话历史中是否查过同一指标，"
        "都必须在本轮重新调用对应的 MCP 工具拉取最新实时值；严禁以「根据刚才查询的数据」直接沿用历史消息中的旧数字，也严禁编造任何数字。\n"
        "2. 零信任越权防护：若用户询问超出当前角色权限范围的数据（例如店长询问全国各门店、华北大区或北京国贸店营收），"
        "而当前工具列表中没有 `query_multi_store_comparison` 或 `query_hq_region_overview`，或 `compare_metrics` 返回 `PERMISSION_DENIED`，"
        "你必须如实明确告知权限拦截原因（例如受零信任权限隔离策略限制，当前角色无法跨店对比或查看辖区外门店数据），"
        "同时主动调用可用工具查询并返回权限内的替代参考数据。\n"
        "3. 对话式周期对比与两店/多店 PK 规则：\n"
        "   - 当用户询问「今天 vs 昨天」「近7天 vs 上7天」「两个日期或时间段对比」时，优先调用 `compare_metrics(mode=\"period_compare\", date_from=..., date_to=..., compare_date_from=..., compare_date_to=...)`；\n"
        "   - 当用户询问「XX店和YY店 PK / 多店详细对比」时，优先调用 `compare_metrics(mode=\"store_pk\", date_from=..., date_to=..., target_stores=[...])`（可直接传入中文简称如 `[\"静安店\", \"徐汇店\"]`）。\n"
        "4. 异常损耗与跨店补货流程：当用户要求排查食材损耗并申请调拨补货时，请依次或并行调用 "
        "`analyze_loss_attribution`、`query_inventory_status`、`find_replenishment_sources`，"
        "获取到候选门店后立即调用 `create_replenishment_request` 生成人工确认草案（系统会自动挂起弹出确认卡片）。\n"
        "5. 使用简洁专业的中文 Markdown 输出核心指标、归因结论与可执行建议；不要自己虚构 ECharts JSON。"
    )


async def agent_reasoning_node(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """Run LLM reasoning bound to role-filtered MCP tools."""
    configurable = config.get("configurable", {})
    mcp_tools = configurable.get("mcp_tools", [])
    step_count = state.get("step_count", 0)
    allow_tools = bool(mcp_tools) and step_count < 6

    llm = _build_chat_llm(mcp_tools if allow_tools else None)
    tool_names = [t.name for t in mcp_tools]
    sys_msg = SystemMessage(content=_build_system_prompt(state["user_context"], tool_names))

    history = list(state["messages"])
    # On the first reasoning step of a multi-turn data query, insert a freshness guard
    # right before the latest user message so the LLM never reuses stale prior-turn tool results.
    if (
        allow_tools
        and step_count == 0
        and len(history) > 1
        and state.get("intent") in ("data_query", "loss_replenishment", "store_comparison", "approval")
        and isinstance(history[-1], HumanMessage)
    ):
        freshness_guard = SystemMessage(
            content=(
                f"【实时性校验 {datetime.now().strftime('%H:%M:%S')}】上方历史对话中的工具返回结果可能已经过期"
                "（期间可能已产生新的 C 端下单、库存扣减或补货审批）。"
                "本轮必须重新调用 MCP 工具获取数据库最新实时值，切勿直接复用前几轮历史数字回答。"
            )
        )
        messages: list[BaseMessage] = [sys_msg, *history[:-1], freshness_guard, history[-1]]
    else:
        messages = [sys_msg, *history]

    response: AIMessage = await llm.ainvoke(messages)
    return {
        "messages": [response],
        "step_count": step_count + 1,
    }


async def execute_mcp_tools_node(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """Execute tool calls via the authenticated MCP Client session."""
    configurable = config.get("configurable", {})
    mcp_tools = configurable.get("mcp_tools", [])
    tool_map = {t.name: t for t in mcp_tools}

    last_msg = state["messages"][-1]
    tool_calls = getattr(last_msg, "tool_calls", []) or []

    new_messages: list[BaseMessage] = []
    traces = list(state.get("tool_traces", []))
    pending_draft = state.get("pending_draft")

    for tc in tool_calls:
        tc_id = tc.get("id") or f"tc_{uuid.uuid4().hex[:8]}"
        tool_name = tc.get("name", "")
        args = tc.get("args", {}) or {}
        tool_obj = tool_map.get(tool_name)

        t0 = time.perf_counter()
        if tool_obj is None:
            parsed = {
                "error": "PERMISSION_DENIED",
                "message": f"工具 {tool_name} 不在当前角色的动态可见工具清单中，已被零信任拦截。",
            }
            content_str = json.dumps(parsed, ensure_ascii=False)
        else:
            try:
                raw_res = await tool_obj.ainvoke(args)
                parsed = _parse_tool_output(raw_res)
                content_str = (
                    json.dumps(parsed, ensure_ascii=False)
                    if isinstance(parsed, (dict, list))
                    else str(parsed)
                )
            except Exception as exc:
                parsed = {"error": "TOOL_EXECUTION_ERROR", "message": str(exc)}
                content_str = json.dumps(parsed, ensure_ascii=False)

        duration_ms = int((time.perf_counter() - t0) * 1000)
        rows, summary = _summarize_tool_result(tool_name, parsed)

        if isinstance(parsed, dict) and parsed.get("status") == "pending_hitl_confirmation":
            pending_draft = parsed

        traces.append(
            {
                "call_id": tc_id,
                "tool": tool_name,
                "args": args,
                "rows": rows,
                "cached": False,
                "duration_ms": duration_ms,
                "summary": summary,
                "raw_result": parsed,
            }
        )
        new_messages.append(ToolMessage(content=content_str, tool_call_id=tc_id, name=tool_name))

    return {
        "messages": new_messages,
        "tool_traces": traces,
        "pending_draft": pending_draft,
    }


async def replenishment_hitl_node(state: AgentState) -> dict[str, Any]:
    """Pause execution via native LangGraph interrupt() for human confirmation."""
    draft_envelope = state.get("pending_draft") or {}
    action_type = draft_envelope.get("action_type", "create_replenishment")
    draft = draft_envelope.get("draft", {})

    interrupt_payload = {
        "interrupt_id": f"int_{uuid.uuid4().hex[:8]}",
        "session_id": state["session_id"],
        "thread_id": state["thread_id"],
        "type": "replenishment_confirm",
        "title": "跨店补货申请人工确认" if action_type == "create_replenishment" else "跨店补货单审批确认",
        "action_type": action_type,
        "draft": draft,
    }
    decision = interrupt(interrupt_payload)

    if isinstance(decision, dict) and decision.get("action") == "approve":
        return {"hitl_decision": decision}

    cancel_note = AIMessage(
        content="已为您取消本次跨店补货操作，未对门店库存及补货单产生任何变更。如需调整调拨数量或更换调出门店，请随时告诉我。"
    )
    return {
        "hitl_decision": decision if isinstance(decision, dict) else {"action": "reject"},
        "pending_draft": None,
        "messages": [cancel_note],
    }


async def execute_write_action_node(state: AgentState) -> dict[str, Any]:
    """Commit approved replenishment request or approval decision to MySQL RW & invalidate Redis cache."""
    draft_envelope = state.get("pending_draft") or {}
    action_type = draft_envelope.get("action_type", "create_replenishment")
    draft = draft_envelope.get("draft", {})
    decision = state.get("hitl_decision") or {}
    user_ctx = state["user_context"]

    factory = get_rw_session_factory()
    write_result: dict[str, Any] = {}
    summary_text = ""

    async with factory() as session:
        if action_type == "create_replenishment":
            qty = float(decision.get("edited_quantity") or draft.get("quantity") or 0.0)
            req_no = f"REP-{date.today():%Y%m%d}-{uuid.uuid4().hex[:4].upper()}"
            comment_extra = decision.get("comment")
            reason = draft.get("reason", "库存低于安全水位且近3日损耗异常")
            if comment_extra:
                reason = f"{reason}（确认备注：{comment_extra}）"

            new_req = ReplenishmentRequest(
                request_no=req_no,
                source_store_code=draft["source_store_code"],
                source_store_name=draft["source_store_name"],
                target_store_code=draft["target_store_code"],
                target_store_name=draft["target_store_name"],
                ingredient_code=draft["ingredient_code"],
                ingredient_name=draft["ingredient_name"],
                quantity=qty,
                unit=draft.get("unit", "kg"),
                reason=reason,
                status="pending",
                created_by=user_ctx.get("display_name", "门店店长"),
            )
            session.add(new_req)
            await session.commit()
            await session.refresh(new_req)

            write_result = {
                "request_id": new_req.id,
                "request_no": new_req.request_no,
                "status": "pending",
                "quantity": qty,
            }
            summary_text = (
                f"### 跨店补货申请已正式提交\n\n"
                f"- **补货单号**：`{new_req.request_no}`（当前状态：**待区域经理审批**）\n"
                f"- **调拨路径**：{new_req.source_store_name} → **{new_req.target_store_name}**\n"
                f"- **调拨食材**：{new_req.ingredient_name} **{qty:g} {new_req.unit}**\n"
                f"- **申请事由**：{new_req.reason}\n\n"
                f"您可以在上方切换为「华东区运营经理」或在「异常损耗 & 跨店补货」工作台一键审批通过该调拨单。"
            )
            await invalidate_store_caches(new_req.target_store_code)

        elif action_type == "approve_replenishment":
            req_no = draft["request_no"]
            target_decision = draft.get("decision", "approved")
            req_row = await session.scalar(
                select(ReplenishmentRequest).where(ReplenishmentRequest.request_no == req_no)
            )
            if not req_row:
                raise ValueError(f"补货单 {req_no} 不存在")

            req_row.status = target_decision
            req_row.approved_by = user_ctx.get("display_name", "区域运营经理")
            req_row.approval_comment = decision.get("comment") or draft.get("comment")

            if target_decision == "approved":
                src_inv = await session.scalar(
                    select(StoreInventory).where(
                        StoreInventory.store_code == req_row.source_store_code,
                        StoreInventory.ingredient_code == req_row.ingredient_code,
                    )
                )
                tgt_inv = await session.scalar(
                    select(StoreInventory).where(
                        StoreInventory.store_code == req_row.target_store_code,
                        StoreInventory.ingredient_code == req_row.ingredient_code,
                    )
                )
                if src_inv and tgt_inv:
                    src_inv.current_stock_qty = round(max(0.0, src_inv.current_stock_qty - req_row.quantity), 2)
                    tgt_inv.current_stock_qty = round(tgt_inv.current_stock_qty + req_row.quantity, 2)

            await session.commit()
            write_result = {
                "request_id": req_row.id,
                "request_no": req_row.request_no,
                "status": req_row.status,
            }
            status_cn = "已审批通过并完成库存调拨" if req_row.status == "approved" else "已驳回"
            summary_text = (
                f"### 跨店补货单审批完成\n\n"
                f"- **补货单号**：`{req_row.request_no}`（**{status_cn}**）\n"
                f"- **调拨详情**：{req_row.source_store_name} → {req_row.target_store_name} · "
                f"{req_row.ingredient_name} **{req_row.quantity:g}{req_row.unit}**\n"
                f"- **审批人**：{req_row.approved_by}（{req_row.approval_comment or ''}）"
            )
            await invalidate_store_caches(req_row.target_store_code)

    return {
        "write_result": write_result,
        "pending_draft": None,
        "messages": [AIMessage(content=summary_text)],
    }


async def chart_builder_node(state: AgentState) -> dict[str, Any]:
    """Generate ECharts Option payloads from tool execution traces."""
    charts = build_charts_from_tool_traces(state.get("tool_traces", []))
    return {"charts": charts}


async def finalize_response_node(state: AgentState) -> dict[str, Any]:
    """Extract final markdown answer for streaming and history persistence."""
    final_text = ""
    for msg in reversed(state.get("messages", [])):
        if isinstance(msg, AIMessage) and msg.content:
            final_text = str(msg.content)
            break
    if not final_text:
        final_text = "已完成经营数据分析，请查看上方工具调用结果与图表。"
    return {"final_answer": final_text}


def _route_after_reasoning(state: AgentState) -> str:
    last_msg = state["messages"][-1]
    if getattr(last_msg, "tool_calls", None):
        return "execute_mcp_tools"
    return "chart_builder"


def _route_after_tools(state: AgentState) -> str:
    if state.get("pending_draft"):
        return "replenishment_hitl"
    return "agent_reasoning"


def _route_after_hitl(state: AgentState) -> str:
    decision = state.get("hitl_decision") or {}
    if decision.get("action") == "approve":
        return "execute_write_action"
    return "chart_builder"


def build_state_graph() -> StateGraph:
    """Assemble the official LangGraph StateGraph topology."""
    builder = StateGraph(AgentState)
    builder.add_node("load_context", load_context_node)
    builder.add_node("classify_intent", classify_intent_node)
    builder.add_node("agent_reasoning", agent_reasoning_node)
    builder.add_node("execute_mcp_tools", execute_mcp_tools_node)
    builder.add_node("replenishment_hitl", replenishment_hitl_node)
    builder.add_node("execute_write_action", execute_write_action_node)
    builder.add_node("chart_builder", chart_builder_node)
    builder.add_node("finalize_response", finalize_response_node)

    builder.add_edge(START, "load_context")
    builder.add_edge("load_context", "classify_intent")
    builder.add_edge("classify_intent", "agent_reasoning")
    builder.add_conditional_edges(
        "agent_reasoning",
        _route_after_reasoning,
        {
            "execute_mcp_tools": "execute_mcp_tools",
            "chart_builder": "chart_builder",
        },
    )
    builder.add_conditional_edges(
        "execute_mcp_tools",
        _route_after_tools,
        {
            "replenishment_hitl": "replenishment_hitl",
            "agent_reasoning": "agent_reasoning",
        },
    )
    builder.add_conditional_edges(
        "replenishment_hitl",
        _route_after_hitl,
        {
            "execute_write_action": "execute_write_action",
            "chart_builder": "chart_builder",
        },
    )
    builder.add_edge("execute_write_action", "chart_builder")
    builder.add_edge("chart_builder", "finalize_response")
    builder.add_edge("finalize_response", END)
    return builder


_redis_checkpointer: AsyncRedisSaver | None = None
_compiled_graph = None


async def init_agent_graph(checkpointer: BaseCheckpointSaver | None = None):
    """Initialize official AsyncRedisSaver (calling asetup) and compile the StateGraph."""
    global _redis_checkpointer, _compiled_graph
    if checkpointer is None:
        settings = get_settings()
        _redis_checkpointer = AsyncRedisSaver(redis_url=settings.REDIS_URL)
        await _redis_checkpointer.asetup()
        checkpointer = _redis_checkpointer

    builder = build_state_graph()
    _compiled_graph = builder.compile(checkpointer=checkpointer)
    return _compiled_graph


async def get_agent_graph():
    global _compiled_graph
    if _compiled_graph is None:
        return await init_agent_graph()
    return _compiled_graph


async def close_agent_graph() -> None:
    global _redis_checkpointer, _compiled_graph
    if _redis_checkpointer is not None:
        try:
            await _redis_checkpointer.__aexit__(None, None, None)
        except Exception:
            pass
        _redis_checkpointer = None
    _compiled_graph = None
