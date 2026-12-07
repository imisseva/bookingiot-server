"""High-level orchestration service for running the LangGraph AI Agent."""
import logging
import time
from django.core.cache import cache
from apps.ai_agent.graph.router import claims_control_completed

log = logging.getLogger(__name__)

_SESSION_TTL_SECONDS = 1800  # 30 minutes
_MAX_HISTORY_MESSAGES = 10


def _session_cache_key(user_id: int | None, session_id: str, hall_id: int | None = None,
                       device_node_id: int | None = None) -> str:
    clean_sid = (session_id or 'default').strip()[:100] or 'default'
    actor = f'node:{device_node_id}' if device_node_id is not None else f'user:{user_id}'
    return f'ai_agent:history:{actor}:{hall_id}:{clean_sid}'


def run_agent(
    *,
    text: str,
    user_id: int | None = None,
    hall_id: int | None = None,
    device_node_id: int | None = None,
    session_id: str = '',
    confirm_action: bool = False,
) -> dict:
    """Invoke the same graph for a user or a room node with isolated history."""
    if (user_id is None) == (device_node_id is None):
        raise ValueError('Exactly one actor identity is required')
    if hall_id is None:
        raise ValueError('A verified hall is required')
    t0 = time.monotonic()
    clean_sid = (session_id or 'default').strip()[:100] or 'default'
    cache_key = _session_cache_key(user_id, clean_sid, hall_id, device_node_id)
    history = cache.get(cache_key) or []
    if not isinstance(history, list):
        history = []

    initial_state = {
        'text': text,
        'user_id': user_id,
        'device_node_id': device_node_id,
        'hall_id': hall_id,
        'session_id': clean_sid,
        'confirm_action': confirm_action,
        'messages': history,
        'llm_latency_ms': 0,
        'tool_latency_ms': 0,
    }

    from apps.ai_agent.graph.builder import get_agent_graph
    graph = get_agent_graph()
    final_state = graph.invoke(initial_state)

    tool_result = final_state.get('tool_result') or {}
    if tool_result.get('code') != 'executed' and claims_control_completed(
        str(final_state.get('reply_text') or '')
    ):
        log.warning('Agent suppressed unverified control claim actor=%s hall_id=%s',
                    device_node_id if device_node_id is not None else user_id, hall_id)
        final_state = {**final_state, 'success': False, 'action': 'control_not_executed',
                       'reply_text': 'Tôi không nghe rõ lệnh điều khiển. Cậu có thể nói lại tên thiết bị không?',
                       'data': {}, 'error_code': 'control_not_executed'}

    reply_text = str(final_state.get('reply_text') or '')
    if final_state.get('success') and reply_text:
        updated_history = [
            *history,
            {'role': 'user', 'content': text},
            {'role': 'assistant', 'content': reply_text},
        ][-_MAX_HISTORY_MESSAGES:]
        cache.set(cache_key, updated_history, timeout=_SESSION_TTL_SECONDS)

    total_ms = int((time.monotonic() - t0) * 1000)
    log.info(
        'Agent finished user_id=%s session_id=%s action=%s total_ms=%d llm_ms=%d tool_ms=%d',
        user_id,
        clean_sid,
        final_state.get('action', 'unknown'),
        total_ms,
        final_state.get('llm_latency_ms', 0),
        final_state.get('tool_latency_ms', 0),
    )
    return final_state
