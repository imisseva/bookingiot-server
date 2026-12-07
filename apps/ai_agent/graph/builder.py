"""LangGraph StateGraph builder for SpaceBook AI Agent."""
from functools import lru_cache
from langgraph.graph import END, START, StateGraph

from .nodes import (
    booking_tool_node,
    chat_node,
    hall_tool_node,
    iot_tool_node,
    meeting_tool_node,
    route_node,
    synthesize_node,
)
from .state import AgentState


def _select_branch(state: AgentState) -> str:
    intent = state.get('intent', 'chat')
    if intent == 'error':
        return END
    if intent in ('light', 'fan', 'iot_status', 'door_unlock'):
        return 'iot_tool'
    if intent in ('list_halls', 'hall_info'):
        return 'hall_tool'
    if intent in ('my_bookings', 'hall_schedule'):
        return 'booking_tool'
    if intent == 'meeting_info':
        return 'meeting_tool'
    return 'chat'


def build_agent_graph():
    """Compile the LangGraph StateGraph with explicit nodes and conditional edges."""
    graph = StateGraph(AgentState)

    graph.add_node('route', route_node)
    graph.add_node('iot_tool', iot_tool_node)
    graph.add_node('hall_tool', hall_tool_node)
    graph.add_node('booking_tool', booking_tool_node)
    graph.add_node('meeting_tool', meeting_tool_node)
    graph.add_node('chat', chat_node)
    graph.add_node('synthesize', synthesize_node)

    graph.add_edge(START, 'route')
    graph.add_conditional_edges(
        'route',
        _select_branch,
        {
            'iot_tool': 'iot_tool',
            'hall_tool': 'hall_tool',
            'booking_tool': 'booking_tool',
            'meeting_tool': 'meeting_tool',
            'chat': 'chat',
            END: END,
        },
    )

    graph.add_edge('iot_tool', 'synthesize')
    graph.add_edge('hall_tool', 'synthesize')
    graph.add_edge('booking_tool', 'synthesize')
    graph.add_edge('meeting_tool', 'synthesize')
    graph.add_edge('synthesize', END)
    graph.add_conditional_edges('chat', lambda state: 'iot_tool' if state.get('recheck_control') else END,
                                {'iot_tool': 'iot_tool', END: END})

    return graph.compile()


@lru_cache(maxsize=1)
def get_agent_graph():
    """Return cached compiled LangGraph instance."""
    return build_agent_graph()
