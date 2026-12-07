import json
import base64
import logging
import os
import time
import uuid

from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt, ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from .services.agent_service import run_agent
from .services.room_access import can_use_agent_in_hall
from .services.voice_service import VoiceServiceError, synthesize_speech, transcribe_audio
from .services.llm_service import LLMTimeoutError, llm_configured
from apps.iot.models import RaspberryNode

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
        'iot_execution_enabled': os.getenv('AI_AGENT_IOT_ENABLED', 'true').strip().lower() in ('1', 'true', 'yes', 'on'),
    })


@require_POST
def stt(request):
    if not _auth_or_none(request):
        return JsonResponse({'success': False, 'error': 'login_required'}, status=401)
    try:
        hall_id = int(request.POST.get('hall_id', ''))
    except (TypeError, ValueError):
        return JsonResponse({'success': False, 'error': 'invalid_hall_id'}, status=400)
    if hall_id <= 0:
        return JsonResponse({'success': False, 'error': 'invalid_hall_id'}, status=400)
    if not can_use_agent_in_hall(request.user, hall_id):
        return JsonResponse({'success': False, 'error': 'room_access_denied',
                             'reply_text': 'Tôi không thể trả lời câu hỏi của bạn.'}, status=403)
    upload = request.FILES.get('file')
    if not upload or upload.size == 0 or upload.size > 10 * 1024 * 1024:
        return JsonResponse({'success': False, 'error': 'invalid_audio_file'}, status=400)
    try:
        transcript = transcribe_audio(upload)
    except VoiceServiceError:
        log.exception('STT failed')
        return JsonResponse({'success': False, 'error': 'stt_unavailable'}, status=503)
    return JsonResponse({'success': True, 'text': transcript})


@require_POST
def tts(request):
    if not _auth_or_none(request):
        return JsonResponse({'success': False, 'error': 'login_required'}, status=401)
    payload = _parse_json(request)
    if payload is None:
        return JsonResponse({'success': False, 'error': 'expected_json'}, status=400)
    text = payload.get('text')
    if not isinstance(text, str) or not text.strip() or len(text) > 1000:
        return JsonResponse({'success': False, 'error': 'invalid_text'}, status=400)
    try:
        audio = synthesize_speech(text.strip())
    except VoiceServiceError:
        log.exception('TTS failed')
        return JsonResponse({'success': False, 'error': 'tts_unavailable'}, status=503)
    return HttpResponse(audio, content_type='audio/mpeg')


def _device_node(request):
    authorization = (request.headers.get('Authorization') or '').strip()
    if not authorization.lower().startswith('bearer '):
        return None
    token = authorization[7:].strip()
    if not token:
        return None
    return RaspberryNode.objects.select_related('hall').filter(api_key=token).first()


def _device_result(text, node):
    request_id = 'agent_' + uuid.uuid4().hex[:12]
    try:
        result = run_agent(text=text, device_node_id=node.pk, hall_id=node.hall_id,
                           session_id='device-default')
    except LLMTimeoutError:
        return {'success': False, 'error': 'llm_timeout', 'request_id': request_id,
                'reply_text': 'Trợ lý phản hồi quá thời gian chờ.'}, 504
    except Exception:
        log.exception('Device Agent failed request_id=%s node_id=%s', request_id, node.pk)
        return {'success': False, 'error': 'agent_unavailable', 'request_id': request_id,
                'reply_text': 'Trợ lý hiện không khả dụng.'}, 503
    return {**result, 'request_id': request_id, 'room_id': node.effective_room_id,
            'transcript': text}, 200


@csrf_exempt
@require_POST
def device_chat(request):
    """Text query from a Pi; its Bearer token fixes the room context."""
    node = _device_node(request)
    if node is None:
        return JsonResponse({'success': False, 'error': 'invalid_device_token'}, status=401)
    payload = _parse_json(request)
    if payload is None:
        return JsonResponse({'success': False, 'error': 'expected_json'}, status=400)
    text = payload.get('text')
    if not isinstance(text, str) or not text.strip() or len(text) > 1500:
        return JsonResponse({'success': False, 'error': 'text_must_be_1_to_1500_chars'}, status=400)
    if 'hall_id' in payload or 'room_id' in payload or 'confirm_action' in payload:
        return JsonResponse({'success': False, 'error': 'device_context_is_token_bound'}, status=400)
    result, status = _device_result(text.strip(), node)
    return JsonResponse(result, status=status)


@csrf_exempt
@require_POST
def device_voice(request):
    """One voice turn: Pi audio -> STT -> room-scoped Agent -> MP3 in JSON."""
    node = _device_node(request)
    if node is None:
        return JsonResponse({'success': False, 'error': 'invalid_device_token'}, status=401)
    if 'hall_id' in request.POST or 'room_id' in request.POST:
        return JsonResponse({'success': False, 'error': 'device_context_is_token_bound'}, status=400)
    upload = request.FILES.get('file')
    if not upload or upload.size == 0 or upload.size > 10 * 1024 * 1024:
        return JsonResponse({'success': False, 'error': 'invalid_audio_file'}, status=400)
    try:
        transcript = transcribe_audio(upload)
    except VoiceServiceError:
        log.exception('Device STT failed node_id=%s', node.pk)
        return JsonResponse({'success': False, 'error': 'stt_unavailable'}, status=503)
    if not transcript:
        return JsonResponse({'success': False, 'action': 'stt_empty', 'transcript': '',
                             'reply_text': 'Tôi không nghe rõ, cậu có thể nói lại được không?'}, status=200)
    result, status = _device_result(transcript, node)
    reply = result.get('reply_text') or ''
    result['audio_base64'] = None
    result['audio_mime_type'] = None
    if reply:
        try:
            result['audio_base64'] = base64.b64encode(synthesize_speech(reply)).decode('ascii')
            result['audio_mime_type'] = 'audio/mpeg'
        except VoiceServiceError:
            log.exception('Device TTS failed node_id=%s', node.pk)
            result['tts_error'] = 'tts_unavailable'
    return JsonResponse(result, status=status)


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
    if type(hall_id) is not int or hall_id <= 0:
        return JsonResponse({'success': False, 'error': 'invalid_hall_id'}, status=400)
    if not can_use_agent_in_hall(request.user, hall_id):
        return JsonResponse({
            'success': False,
            'error': 'room_access_denied',
            'reply_text': 'Tôi không thể trả lời câu hỏi của bạn.',
        }, status=403)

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
