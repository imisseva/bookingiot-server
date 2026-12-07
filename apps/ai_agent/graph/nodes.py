"""LangGraph nodes for routing, tool execution, chat, and response synthesis."""
import json
import logging
import time

from apps.ai_agent.prompts import TOOL_SYNTHESIS_PROMPT
from apps.ai_agent.tools.device_tools import (
    device_hall_info, device_iot_status, device_meeting_info, device_schedule,
    device_set_level,
)
from apps.ai_agent.services.llm_service import (
    LLMConfigurationError,
    LLMTimeoutError,
    LLMUpstreamError,
    complete_chat,
    llm_configured,
)
from apps.ai_agent.tools import (
    check_hall_availability,
    get_active_or_upcoming_meeting,
    get_hall_detail,
    get_hall_iot_status,
    get_meeting_participants_and_attendance,
    get_my_bookings,
    issue_door_unlock_command,
    issue_level_command,
    list_halls,
)
from .router import chat_reply, classify, classify_claimed_control, claims_control_completed
from .state import AgentState

log = logging.getLogger(__name__)


def route_node(state: AgentState) -> AgentState:
    """Analyze transcript and decide target branch."""
    text = state.get('text', '')
    try:
        routed, llm_ms = classify(text)
    except LLMTimeoutError:
        return {
            'intent': 'error',
            'success': False,
            'action': 'llm_timeout',
            'error_code': 'llm_timeout',
            'error': 'Hệ thống AI phản hồi quá thời gian chờ.',
            'reply_text': 'Xin lỗi, hệ thống AI đang phản hồi chậm. Vui lòng thử lại sau.',
            'llm_latency_ms': state.get('llm_latency_ms', 0),
        }
    except (LLMUpstreamError, LLMConfigurationError) as exc:
        log.warning('Router LLM error (%s); falling back to heuristic', exc)
        from .router import heuristic_route
        routed = heuristic_route(text)
        llm_ms = 0

    return {
        'intent': routed.get('intent', 'chat'),
        'level': routed.get('level'),
        'hall_name': None if state.get('hall_id') else routed.get('hall_name'),
        'llm_latency_ms': state.get('llm_latency_ms', 0) + llm_ms,
    }


def iot_tool_node(state: AgentState) -> AgentState:
    """Execute IoT status or device control tools with strict permission & dry-run guards."""
    t0 = time.monotonic()
    intent = state.get('intent')
    node_id = state.get('device_node_id')
    if node_id is not None:
        if intent == 'iot_status':
            result, action = device_iot_status(node_id), 'iot_status'
        elif intent in {'light', 'fan'}:
            result = device_set_level(node_id, intent, state.get('level'))
            if result.get('code') == 'dry_run':
                action = f'{intent}_dry_run'
            else:
                action = f'{intent}_control' if result.get('ok') else f'{intent}_rejected'
        else:
            result = {'ok': False, 'code': 'permission_denied',
                      'message': 'Tôi không thể mở cửa bằng lệnh giọng nói.'}
            action = 'permission_denied'
        return {'tool_name': f'iot_{intent}', 'tool_result': result, 'action': action,
                'tool_latency_ms': state.get('tool_latency_ms', 0) + int((time.monotonic() - t0) * 1000)}
    user_id = state['user_id']
    hall_id = state.get('hall_id')
    hall_name = state.get('hall_name')
    confirmed = bool(state.get('confirm_action', False))

    if intent == 'iot_status':
        result = get_hall_iot_status(user_id=user_id, hall_id=hall_id, hall_name=hall_name)
        action = 'iot_status'
    elif intent == 'door_unlock':
        result = issue_door_unlock_command(
            user_id=user_id,
            hall_id=hall_id,
            confirmed=confirmed,
            hall_name=hall_name,
        )
        action = (
            'door_confirmation_required'
            if result.get('code') == 'confirmation_required'
            else ('door_dry_run' if result.get('simulated') else 'door_unlock')
        )
    else:
        device_code = 'light' if intent == 'light' else 'fan'
        result = issue_level_command(
            user_id=user_id,
            hall_id=hall_id,
            device_code=device_code,
            level=state.get('level'),
            confirmed=confirmed,
            hall_name=hall_name,
        )
        if result.get('code') == 'dry_run':
            action = f'{device_code}_dry_run'
        elif result.get('ok'):
            action = f'{device_code}_control'
        else:
            action = f'{device_code}_rejected'

    tool_ms = int((time.monotonic() - t0) * 1000)
    return {
        'tool_name': f'iot_{intent}',
        'tool_result': result,
        'action': action,
        'tool_latency_ms': state.get('tool_latency_ms', 0) + tool_ms,
    }


def hall_tool_node(state: AgentState) -> AgentState:
    """Execute hall list or hall detail tools."""
    t0 = time.monotonic()
    intent = state.get('intent')
    node_id = state.get('device_node_id')
    if node_id is not None:
        result = device_hall_info(node_id)
        if intent == 'list_halls':
            result = {'ok': True, 'count': 1, 'halls': [result['hall']]}
        action = intent
        return {'tool_name': action, 'tool_result': result, 'action': action,
                'tool_latency_ms': state.get('tool_latency_ms', 0) + int((time.monotonic() - t0) * 1000)}
    user_id = state['user_id']
    if intent == 'hall_info':
        result = get_hall_detail(
            user_id=user_id,
            hall_id=state.get('hall_id'),
            hall_name=state.get('hall_name'),
        )
        action = 'hall_info'
    else:
        result = list_halls(user_id=user_id, hall_id=state.get('hall_id'))
        action = 'list_halls'
    tool_ms = int((time.monotonic() - t0) * 1000)
    return {
        'tool_name': action,
        'tool_result': result,
        'action': action,
        'tool_latency_ms': state.get('tool_latency_ms', 0) + tool_ms,
    }


def booking_tool_node(state: AgentState) -> AgentState:
    """Execute booking schedule or user booking lookup tools."""
    t0 = time.monotonic()
    intent = state.get('intent')
    node_id = state.get('device_node_id')
    if node_id is not None:
        if intent == 'hall_schedule':
            result, action = device_schedule(node_id), 'hall_schedule'
        else:
            result, action = ({'ok': False, 'code': 'user_required',
                               'message': 'Tôi không biết bạn là ai để xem lịch họp cá nhân.'}, 'my_bookings')
        return {'tool_name': action, 'tool_result': result, 'action': action,
                'tool_latency_ms': state.get('tool_latency_ms', 0) + int((time.monotonic() - t0) * 1000)}
    user_id = state['user_id']
    if intent == 'hall_schedule':
        result = check_hall_availability(
            user_id=user_id,
            hall_id=state.get('hall_id'),
            hall_name=state.get('hall_name'),
        )
        action = 'hall_schedule'
    else:
        result = get_my_bookings(user_id=user_id, hall_id=state.get('hall_id'))
        action = 'my_bookings'
    tool_ms = int((time.monotonic() - t0) * 1000)
    return {
        'tool_name': action,
        'tool_result': result,
        'action': action,
        'tool_latency_ms': state.get('tool_latency_ms', 0) + tool_ms,
    }


def meeting_tool_node(state: AgentState) -> AgentState:
    """Execute active meeting and attendance inspection tools."""
    t0 = time.monotonic()
    node_id = state.get('device_node_id')
    if node_id is not None:
        result = device_meeting_info(node_id)
        return {'tool_name': 'meeting_info', 'tool_result': result, 'action': 'meeting_info',
                'tool_latency_ms': state.get('tool_latency_ms', 0) + int((time.monotonic() - t0) * 1000)}
    user_id = state['user_id']
    hall_id = state.get('hall_id')
    result = get_meeting_participants_and_attendance(user_id=user_id, hall_id=hall_id)
    if not result.get('found'):
        result = get_active_or_upcoming_meeting(user_id=user_id, hall_id=hall_id)
    tool_ms = int((time.monotonic() - t0) * 1000)
    return {
        'tool_name': 'meeting_info',
        'tool_result': result,
        'action': 'meeting_info',
        'tool_latency_ms': state.get('tool_latency_ms', 0) + tool_ms,
    }


def chat_node(state: AgentState) -> AgentState:
    """Handle general conversation with Qwen3-8B."""
    text = state.get('text', '')
    history = state.get('messages') or []
    try:
        reply, llm_ms = chat_reply(text, history=history)
        if claims_control_completed(reply):
            try:
                proposal, recheck_ms = classify_claimed_control(text, reply)
            except (LLMTimeoutError, LLMUpstreamError, LLMConfigurationError):
                proposal, recheck_ms = None, 0
            if proposal is not None:
                return {
                    'intent': proposal['intent'],
                    'level': proposal['level'],
                    'recheck_control': True,
                    'reply_text': '',
                    'llm_latency_ms': state.get('llm_latency_ms', 0) + llm_ms + recheck_ms,
                }
            return {
                'success': False,
                'action': 'control_not_executed',
                'reply_text': 'Tôi không nghe rõ lệnh điều khiển. Cậu có thể nói lại tên thiết bị không?',
                'data': {},
                'llm_latency_ms': state.get('llm_latency_ms', 0) + llm_ms + recheck_ms,
            }
        return {
            'success': True,
            'action': 'chat_reply',
            'reply_text': reply,
            'data': {},
            'llm_latency_ms': state.get('llm_latency_ms', 0) + llm_ms,
        }
    except LLMTimeoutError:
        return {
            'success': False,
            'action': 'llm_timeout',
            'error_code': 'llm_timeout',
            'error': 'LLM request timed out',
            'reply_text': 'Xin lỗi, trợ lý AI phản hồi quá thời gian chờ. Vui lòng thử lại.',
            'data': {},
        }
    except (LLMUpstreamError, LLMConfigurationError):
        return {
            'success': True,
            'action': 'chat_reply',
            'reply_text': 'Tôi không nghe rõ, cậu có thể nói lại được không?',
            'data': {},
        }


def _deterministic_tool_reply(action: str, result: dict) -> str:
    """Format safe, accurate Vietnamese reply from tool result without LLM hallucination."""
    if result.get('message') and (
        not result.get('ok')
        or result.get('code') in ('dry_run', 'executed', 'already_at_target', 'confirmation_required', 'permission_denied')
    ):
        return str(result['message'])

    if action == 'list_halls':
        halls = result.get('halls') or []
        if not halls:
            return 'Hiện chưa có phòng họp nào trong hệ thống.'
        names = ', '.join(f"{h['name']} ({h['capacity']} chỗ)" for h in halls[:5])
        return f'Hệ thống hiện có {len(halls)} phòng họp: {names}.'

    if action == 'hall_info' and result.get('ok'):
        h = result.get('hall', {})
        eq_count = len(result.get('equipments') or [])
        return (
            f"Phòng {h.get('name')} ở {h.get('location')}, sức chứa {h.get('capacity')} người, "
            f"trạng thái {h.get('status')}, có {eq_count} thiết bị."
        )

    if action == 'iot_status' and result.get('ok'):
        return (
            f"Tại {result.get('hall_name')}: đèn {result.get('light_level') or 0}%, "
            f"quạt {result.get('fan_level') or 0}%, nhiệt độ {result.get('temperature')}°C, "
            f"độ ẩm {result.get('humidity')}%, hiện có {result.get('occupancy')} người."
        )

    if action == 'my_bookings':
        bookings = result.get('bookings') or []
        if not bookings:
            return 'Bạn hiện không có cuộc họp sắp tới nào.'
        first = bookings[0]
        return (
            f"Bạn có {len(bookings)} cuộc họp sắp tới. Gần nhất là \"{first['title']}\" "
            f"tại {first['hall_name']} lúc {first['start_at']} ({first['status']})."
        )

    if action == 'hall_schedule' and result.get('ok'):
        slots = result.get('booked_slots') or []
        if not slots:
            return f"Phòng {result.get('hall_name')} ngày {result.get('date')} hiện chưa có lịch đặt nào."
        summary = '; '.join(f"{s['start_at']}-{s['end_at']} ({s['title']})" for s in slots[:3])
        return f"Phòng {result.get('hall_name')} ngày {result.get('date')} đã có {len(slots)} lịch: {summary}."

    if action == 'meeting_info':
        if not result.get('found'):
            return result.get('message') or 'Không tìm thấy cuộc họp nào phù hợp.'
        late = result.get('late_members') or []
        if late:
            names = ', '.join(f"{m['name']} (trễ {m['late_minutes']} phút)" for m in late[:3])
            return f"Cuộc họp \"{result.get('title')}\" tại {result.get('hall_name')} có thành viên đi trễ: {names}."
        return (
            f"Cuộc họp \"{result.get('title')}\" tại {result.get('hall_name')} "
            f"có {len(result.get('participants') or [])} thành viên, chưa ghi nhận ai đi trễ."
        )

    return str(result.get('message') or 'Đã xử lý yêu cầu.')


def synthesize_node(state: AgentState) -> AgentState:
    """Synthesize final Vietnamese reply from tool execution result."""
    action = state.get('action', 'chat_reply')
    result = state.get('tool_result') or {}
    ok = bool(result.get('ok', False))
    fallback_reply = _deterministic_tool_reply(action, result)

    # For IoT writes, errors, or confirmation gates, never risk LLM rephrasing.
    skip_llm = (
        not ok
        or action.startswith(('light', 'fan', 'door'))
        or not llm_configured()
    )
    if skip_llm:
        return {
            'success': ok,
            'action': action,
            'reply_text': fallback_reply,
            'data': result,
        }

    try:
        summary, llm_ms = complete_chat(
            [
                {'role': 'system', 'content': TOOL_SYNTHESIS_PROMPT},
                {
                    'role': 'user',
                    'content': (
                        f"Câu hỏi: {state.get('text', '')}\n"
                        f"Dữ liệu công cụ: {json.dumps(result, ensure_ascii=False)}"
                    ),
                },
            ],
            max_tokens=150,
            temperature=0.3,
        )
        return {
            'success': True,
            'action': action,
            'reply_text': summary or fallback_reply,
            'data': result,
            'llm_latency_ms': state.get('llm_latency_ms', 0) + llm_ms,
        }
    except (LLMTimeoutError, LLMUpstreamError, LLMConfigurationError):
        return {
            'success': True,
            'action': action,
            'reply_text': fallback_reply,
            'data': result,
        }
