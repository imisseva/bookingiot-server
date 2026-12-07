"""LangGraph state definition for SpaceBook AI Agent."""
from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
    text: str
    user_id: int | None
    device_node_id: int | None
    hall_id: int | None
    hall_name: str | None
    session_id: str
    confirm_action: bool
    messages: list[dict[str, str]]
    intent: str
    level: int | None
    recheck_control: bool
    tool_name: str
    tool_result: dict[str, Any]
    action: str
    reply_text: str
    data: dict[str, Any]
    success: bool
    error: str | None
    error_code: str | None
    llm_latency_ms: int
    tool_latency_ms: int
