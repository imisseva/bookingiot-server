import json
import logging
import os
import time
import uuid

from django.http import JsonResponse
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from .services.agent_service import run_agent
from .services.llm_service import LLMTimeoutError, llm_configured

log = logging.getLogger(__name__)


def _auth_or_none(request):
    return bool(request.user.is_authenticated and request.user.is_active)


def _parse_json(request):
    content_type = (request.content_type or '').split(';')[0].strip().lower()
    if content_type != 'application/json':
        return None
    try:
        payload = json.loads(request.body.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


@require_GET
@ensure_csrf_cookie
def health(request):
    """Health check and CSRF cookie bootstrap endpoint."""
    return JsonResponse({
        'ok': True,
        'service': 'ai_agent',
        'graph': 'langgraph',
        'llm_configured': llm_configured(),
        'iot_execution_enabled': os.getenv('AI_AGENT_IOT_ENABLED', 'false').strip().lower() in ('1', 'true', 'yes', 'on'),
    })


@require_POST
def chat(request):
    """Process voice/text transcript through LangGraph AI Agent and return JSON."""
    if not _auth_or_none(request):
        return JsonResponse({'success': False, 'error': 'login_required'}, status=401)

    payload = _parse_json(request)
    if payload is None:
        return JsonResponse({'success': False, 'error': 'expected_json'}, status=400)

    text = payload.get('text')
    if not isinstance(text, str) or not text.strip() or len(text) > 1500:
        return JsonResponse({'success': False, 'error': 'text_must_be_1_to_1500_chars'}, status=400)

    hall_id = payload.get('hall_id')
    if hall_id is not None and (type(hall_id) is not int or hall_id <= 0):
        return JsonResponse({'success': False, 'error': 'invalid_hall_id'}, status=400)

    session_id = payload.get('session_id', 'default')
    if session_id is None:
        session_id = 'default'
    if not isinstance(session_id, str) or len(session_id) > 100:
        return JsonResponse({'success': False, 'error': 'invalid_session_id'}, status=400)
    clean_session_id = session_id.strip() or 'default'

    confirm_action = payload.get('confirm_action', False)
    if type(confirm_action) is not bool:
        return JsonResponse({'success': False, 'error': 'invalid_confirm_action'}, status=400)

    request_id = 'agent_' + uuid.uuid4().hex[:12]
    clean_text = text.strip()
    t0 = time.monotonic()

    try:
        state = run_agent(
            text=clean_text,
            user_id=request.user.pk,
            hall_id=hall_id,
            session_id=clean_session_id,
            confirm_action=confirm_action,
        )
    except LLMTimeoutError:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        log.warning('Agent LLM timeout request_id=%s user_id=%s elapsed_ms=%d', request_id, request.user.pk, elapsed_ms)
        return JsonResponse({
            'success': False,
            'error': 'llm_timeout',
            'request_id': request_id,
            'transcript': clean_text,
            'reply_text': 'Hệ thống AI phản hồi quá thời gian chờ. Vui lòng thử lại.',
            'action': 'llm_timeout',
            'data': {},
            'session_id': clean_session_id,
        }, status=504)
    except Exception:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        log.exception('Agent failed request_id=%s user_id=%s elapsed_ms=%d', request_id, request.user.pk, elapsed_ms)
        return JsonResponse({
            'success': False,
            'error': 'agent_unavailable',
            'request_id': request_id,
            'transcript': clean_text,
            'reply_text': 'Trợ lý AI hiện không khả dụng. Vui lòng thử lại sau.',
            'action': 'agent_error',
            'data': {},
            'session_id': clean_session_id,
        }, status=503)

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    log.info(
        'API /api/agent/chat/ request_id=%s user_id=%s action=%s total_ms=%d llm_ms=%d tool_ms=%d',
        request_id,
        request.user.pk,
        state.get('action', 'chat_reply'),
        elapsed_ms,
        state.get('llm_latency_ms', 0),
        state.get('tool_latency_ms', 0),
    )

    if state.get('error_code') == 'llm_timeout':
        return JsonResponse({
            'success': False,
            'error': 'llm_timeout',
            'request_id': request_id,
            'transcript': clean_text,
            'reply_text': state.get('reply_text', 'Hệ thống AI phản hồi quá thời gian chờ.'),
            'action': 'llm_timeout',
            'data': {},
            'session_id': clean_session_id,
        }, status=504)

    return JsonResponse({
        'success': bool(state.get('success', False)),
        'request_id': request_id,
        'transcript': clean_text,
        'reply_text': state.get('reply_text', ''),
        'action': state.get('action', 'chat_reply'),
        'data': state.get('data', {}),
        'session_id': clean_session_id,
    })
