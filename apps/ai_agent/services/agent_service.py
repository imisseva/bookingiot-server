"""High-level orchestration service for running the LangGraph AI Agent."""
import logging
import time
from django.core.cache import cache

log = logging.getLogger(__name__)

_SESSION_TTL_SECONDS = 1800  # 30 minutes
_MAX_HISTORY_MESSAGES = 10


def _session_cache_key(user_id: int, session_id: str) -> str:
    clean_sid = (session_id or 'default').strip()[:100] or 'default'
    return f'ai_agent:history:{int(user_id)}:{clean_sid}'


def run_agent(
    *,
    text: str,
    user_id: int,
    hall_id: int | None = None,
    session_id: str = '',
    confirm_action: bool = False,
) -> dict:
    """Invoke the compiled LangGraph agent with isolated per-user session history."""
    t0 = time.monotonic()
    clean_sid = (session_id or 'default').strip()[:100] or 'default'
    cache_key = _session_cache_key(user_id, clean_sid)
    history = cache.get(cache_key) or []
    if not isinstance(history, list):
        history = []

    initial_state = {
        'text': text,
        'user_id': user_id,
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
