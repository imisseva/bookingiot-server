"""Vietnamese intent routing and chat helpers backed by Modal Qwen3-8B."""
import json
import logging
import re
import unicodedata

from apps.ai_agent.prompts import INTENT_CLASSIFIER_PROMPT, SYSTEM_PROMPT_ALEXA
from apps.ai_agent.services.llm_service import (
    LLMConfigurationError,
    LLMTimeoutError,
    LLMUpstreamError,
    complete_chat,
    llm_configured,
)

log = logging.getLogger(__name__)

_ALLOWED_INTENTS = {
    'chat',
    'list_halls',
    'hall_info',
    'iot_status',
    'light',
    'fan',
    'door_unlock',
    'my_bookings',
    'hall_schedule',
    'meeting_info',
}


def _fold(s: str) -> str:
    normalized = unicodedata.normalize('NFD', (s or '').lower())
    return ''.join(c for c in normalized if unicodedata.category(c) != 'Mn').replace('đ', 'd')


def _extract_level(folded_text: str) -> int | None:
    m = re.search(r'(?<!\d)(100|[1-9]?\d)\s*(?:%|phan tram)', folded_text)
    if m:
        return int(m.group(1))
    if any(x in folded_text for x in ('bat ', 'mo ', 'sang ', 'toi da', 'het cong suat')):
        return 100
    if any(x in folded_text for x in ('tat ', 'dong ', 've 0')):
        return 0
    return None


def heuristic_route(text: str) -> dict:
    """Deterministic Vietnamese intent fallback and safety boundary."""
    t = _fold(text)
    if re.search(r'\b(?:dung|chua|cam)\b', t) or re.search(
        r'\bkhong\s+(?:bat|tat|mo|dong|chinh|giam|tang|dat|set)\b', t
    ):
        return {'intent': 'chat', 'level': None, 'hall_name': None}

    if any(w in t for w in ('trang thai thiet bi', 'nhiet do', 'do am', 'cam bien', 'bao nhieu do', 'den dang', 'quat dang')):
        return {'intent': 'iot_status', 'level': None, 'hall_name': None}

    if any(w in t for w in ('mo cua', 'mo khoa cua', 'mo chot cua')):
        return {'intent': 'door_unlock', 'level': None, 'hall_name': None}

    if any(w in t for w in ('den ', 'den.', 'den%', 'anh sang')) or t.endswith('den'):
        if any(x in t for x in ('bat ', 'tat ', 'chinh ', 'giam ', 'tang ', 'mo ', 'dat ', 'set ')):
            return {'intent': 'light', 'level': _extract_level(t), 'hall_name': None}

    if any(w in t for w in ('quat', 'gio ')):
        if any(x in t for x in ('bat ', 'tat ', 'chinh ', 'giam ', 'tang ', 'mo ', 'dat ', 'set ')):
            return {'intent': 'fan', 'level': _extract_level(t), 'hall_name': None}

    if any(x in t for x in ('ai di muon', 'ai den tre', 'di tre', 'thanh vien', 'nguoi tham gia', 'bat dau hop', 'cuoc hop hien tai')):
        return {'intent': 'meeting_info', 'level': None, 'hall_name': None}

    if any(x in t for x in ('lich phong', 'phong trong', 'tinh trang dat phong', 'con trong')):
        return {'intent': 'hall_schedule', 'level': None, 'hall_name': None}

    if any(x in t for x in ('lich hop', 'cuoc hop cua toi', 'cuoc hop sap toi', 'toi co hop')):
        return {'intent': 'my_bookings', 'level': None, 'hall_name': None}

    if any(x in t for x in ('danh sach phong', 'co nhung phong', 'phong hop nao', 'cac phong hop')):
        return {'intent': 'list_halls', 'level': None, 'hall_name': None}

    if any(x in t for x in ('thong tin phong', 'suc chua phong', 'thiet bi phong')):
        return {'intent': 'hall_info', 'level': None, 'hall_name': None}

    return {'intent': 'chat', 'level': None, 'hall_name': None}


def classify(text: str) -> tuple[dict, int]:
    """Classify user intent using Qwen3-8B with deterministic safety validation."""
    fallback = heuristic_route(text)
    if not llm_configured():
        return fallback, 0

    try:
        raw, latency_ms = complete_chat(
            [
                {'role': 'system', 'content': INTENT_CLASSIFIER_PROMPT},
                {'role': 'user', 'content': text},
            ],
            max_tokens=140,
            temperature=0.0,
        )
        if not raw:
            return fallback, latency_ms
        if raw.startswith('```'):
            raw = re.sub(r'^```(?:json)?\s*|\s*```$', '', raw).strip()
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            return fallback, latency_ms

        intent = parsed.get('intent')
        if intent not in _ALLOWED_INTENTS:
            return fallback, latency_ms

        hall_name = parsed.get('hall_name')
        if not isinstance(hall_name, str) or not hall_name.strip():
            hall_name = None
        else:
            hall_name = hall_name.strip()[:80]

        # Safety boundary: require explicit device/door command in text before IoT write.
        if intent in {'light', 'fan'}:
            if fallback['intent'] != intent:
                return fallback, latency_ms
            level = parsed.get('level')
            if type(level) is not int or not (0 <= level <= 100):
                level = fallback['level']
            return {'intent': intent, 'level': level, 'hall_name': hall_name}, latency_ms

        if intent == 'door_unlock' and fallback['intent'] != 'door_unlock':
            return fallback, latency_ms

        return {'intent': intent, 'level': None, 'hall_name': hall_name}, latency_ms
    except (LLMTimeoutError, LLMUpstreamError, LLMConfigurationError):
        raise
    except Exception:
        log.warning('Intent JSON parse failed; using deterministic route', exc_info=True)
        return fallback, 0


def chat_reply(text: str, history: list[dict[str, str]] | None = None) -> tuple[str, int]:
    """Generate short Vietnamese response via Modal Qwen3-8B."""
    fallback = f'Tôi đã nhận được yêu cầu của bạn. Bạn vừa nói: {text}'
    if not llm_configured():
        return fallback, 0

    messages: list[dict[str, str]] = [{'role': 'system', 'content': SYSTEM_PROMPT_ALEXA}]
    if history:
        for msg in history[-6:]:
            role = msg.get('role')
            content = msg.get('content')
            if role in ('user', 'assistant') and isinstance(content, str) and content.strip():
                messages.append({'role': role, 'content': content.strip()})
    messages.append({'role': 'user', 'content': text})

    content, latency_ms = complete_chat(messages, max_tokens=150, temperature=0.5)
    return (content[:1000] if content else fallback), latency_ms
