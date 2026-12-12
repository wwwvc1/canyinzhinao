from typing import Annotated, Any, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    """LangGraph workflow state persisted via AsyncRedisSaver."""

    messages: Annotated[list[BaseMessage], add_messages]
    user_context: dict[str, Any]
    session_id: str
    thread_id: str
    intent: str
    tool_traces: list[dict[str, Any]]
    charts: list[dict[str, Any]]
    pending_draft: dict[str, Any] | None
    hitl_decision: dict[str, Any] | None
    write_result: dict[str, Any] | None
    final_answer: str
    step_count: int
