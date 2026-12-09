import io
import json
import uuid
from datetime import timedelta, timezone as dt_timezone
import openpyxl
from PIL import Image, ImageDraw
from django.conf import settings
from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from django.db.models import Avg, Count, Max, Q
from django.core.files.base import ContentFile

from apps.halls.models import Hall
from apps.accounts.models import Account
from apps.accounts.decorators import admin_required
from apps.bookings.models import Booking, MeetingParticipant, AttendanceLog
from apps.accounts.face_service import (
    extract_single_embedding,
    match_face_vector,
    generate_deterministic_vector,
    FaceExtractionError,
)
from apps.notifications.services import notify_stranger_alert
from apps.accounts.supabase_storage import upload_stranger_snapshot
from .models import (
    RaspberryNode,
    IoTDevice,
    DeviceCommand,
    SensorReading,
    AccessEvent,
    OccupancyEvent,
    IoTAlert,
)
from .forms import IoTDeviceForm
from .automation import (
    hall_supports_iot,
    ensure_hall_iot_setup,
    ensure_hall_iot_setup_if_needed,
    send_device_command,
    evaluate_hall_automation,
)
from .mqtt_client import handle_occupancy_event_payload, handle_sensors_payload


def _extract_bearer_token(request):
    auth_header = (request.headers.get('Authorization') or '').strip()
    if auth_header.lower().startswith('bearer '):
        return auth_header[7:].strip()
    return (
        request.headers.get('X-Node-Key')
        or request.POST.get('node_key')
        or request.GET.get('key')
        or ''
    ).strip()


def _get_node_or_hall_from_request(request):
    """
    Xác thực Raspberry Pi qua `Authorization: Bearer <DEVICE_TOKEN>` (hoặc `X-Node-Key`),
    hoặc cho phép Admin/Host gọi từ trình giả lập trên Web.
    """
    token = _extract_bearer_token(request)
    if token:
        node = RaspberryNode.objects.select_related('hall').filter(api_key=token).first()
        if node:
            node.is_online = True
            node.last_seen = timezone.now()
            node.save(update_fields=['is_online', 'last_seen'])
            return node.hall, node

    if request.user.is_authenticated and (request.user.role == 'Admin' or request.user.is_superuser):
        hall_id = request.POST.get('hall_id') or request.GET.get('hall_id')
        room_id = request.POST.get('room_id') or request.GET.get('room_id')
        hall = None
        if hall_id:
            hall = Hall.objects.filter(id=hall_id).first()
        elif room_id:
            node_by_room = RaspberryNode.objects.select_related('hall').filter(room_id=room_id).first()
            if node_by_room:
                hall = node_by_room.hall
        if hall and hall_supports_iot(hall):
            node, _ = ensure_hall_iot_setup(hall)
            return hall, node

    return None, None


def _get_user_hall_control_context(user, hall):
    """
    Kiểm tra quyền điều khiển thiết bị IoT trong phòng họp:
    - Admin: Luôn có quyền điều khiển.
    - Người chủ trì (Host): Có quyền điều khiển khi họ có cuộc họp ĐÃ ĐƯỢC ADMIN DUYỆT tại phòng này
      và thời gian hiện tại nằm trong khung [start_at - 30 phút, end_at].
    - User bình thường: Chỉ xem thông tin mô tả phòng.
    """
    now = timezone.now()
    if not user.is_authenticated:
        return {'can_control': False, 'active_host_booking': None, 'upcoming_host_booking': None}

    active_host_booking = Booking.objects.filter(
        hall=hall,
        user=user,
        status='Duyệt',
        start_at__lte=now + timedelta(minutes=30),
        end_at__gte=now,
    ).order_by('start_at').first()

    upcoming_host_booking = Booking.objects.filter(
        hall=hall,
        user=user,
        status='Duyệt',
        start_at__gt=now + timedelta(minutes=30),
    ).order_by('start_at').first()

    can_control = (user.role == 'Admin') or (active_host_booking is not None)

    return {
        'can_control': can_control,
        'active_host_booking': active_host_booking,
        'upcoming_host_booking': upcoming_host_booking,
    }


def _can_user_control_hall(user, hall):
    return _get_user_hall_control_context(user, hall)['can_control']


def _find_active_booking_for_hall(hall):
    """
    Tìm cuộc họp ĐÃ DUYỆT tại phòng đang diễn ra (cho phép sớm 30 phút trước start_at).
    """
    now = timezone.now()
    active = Booking.objects.filter(
        hall=hall,
        status='Duyệt',
        start_at__lte=now + timedelta(minutes=30),
        end_at__gte=now,
    ).order_by('start_at').first()

    if active:
        return active

    return Booking.objects.filter(
        hall=hall,
        status='Duyệt',
        end_at__gte=now - timedelta(hours=2),
    ).order_by('start_at').first()


def _format_v2_recognition_response(request_id, matched_user, similarity, granted, reason, extra=None):
    """
    Trả đúng cấu trúc JSON Đặc tả v2.0 (Mục 4):
    {
      "request_id": "rec_000101",
      "recognized": true/false,
      "person": {"id": "person_123", "name": "Nguyen Van A"} | null,
      "similarity": 0.91,
      "access": {"granted": true/false, "reason": "authorized" | ...}
    }
    """
    expire_seconds = int(getattr(settings, 'IOT_COMMAND_EXPIRE_SECONDS', 60))
    expires_at_iso = (timezone.now() + timedelta(seconds=expire_seconds)).astimezone(dt_timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

    body = {
        'request_id': request_id,
        'recognized': matched_user is not None,
        'person': (
            {
                'id': f"person_{matched_user.id}",
                'name': matched_user.fullname or matched_user.username,
            }
            if matched_user
            else None
        ),
        'similarity': round(float(similarity or 0.0), 4),
        'access': {
            'granted': bool(granted),
            'reason': reason,
        },
        'expires_at': expires_at_iso,
    }
    if extra:
        body.update(extra)
    return body


@csrf_exempt
def api_v1_recognitions(request):
    """
    Giao thức v2.0 — Mục 4: Luồng ảnh và kết quả xác thực HTTPS.
    POST /api/v1/recognitions
    Authorization: Bearer <DEVICE_TOKEN>
    Content-Type: multipart/form-data

    Trường Pi gửi:
      - image: JPEG khuôn mặt đã align 112x112
      - request_id: mã duy nhất của lần nhận diện
      - room_id: vd "room-01"
      - device_id: vd "pi-room-01"
      - purpose: "entry"
      - captured_at: ISO8601 UTC (tùy chọn)

    QUAN TRỌNG (Spec v2.0):
      - Gọi Hugging Face `/extract_single` với `crop_face=false`.
      - CHỈ trả quyền mở cửa (`access.granted`), KHÔNG tăng `hall.occupancy` tại bước này!
      - Số người chỉ tăng sau khi Pi gửi MQTT `person_entered` (xác nhận chuỗi IR_OUT -> IR_IN).
    """
    if request.method != 'POST':
        return JsonResponse({'error': 'Method not allowed'}, status=405)

    hall, node = _get_node_or_hall_from_request(request)
    if not hall:
        return JsonResponse(
            {'error': 'Không xác thực được thiết bị Raspberry Pi (Thiếu hoặc sai Bearer token).'},
            status=401,
        )

    ensure_hall_iot_setup(hall)

    # Kiểm tra khớp room_id nếu Pi gửi kèm
    req_room_id = (request.POST.get('room_id') or '').strip()
    if req_room_id and node and node.effective_room_id != req_room_id:
        return JsonResponse(
            {'error': f'room_id ({req_room_id}) không khớp với token của phòng {node.effective_room_id}.'},
            status=403,
        )

    request_id = (request.POST.get('request_id') or '').strip() or f"rec_{uuid.uuid4().hex[:10]}"

    # Chống replay request_id giữa các phòng khác nhau
    other_hall_event = AccessEvent.objects.filter(request_id=request_id).exclude(hall=hall).first()
    if other_hall_event:
        return JsonResponse(
            _format_v2_recognition_response(
                request_id=request_id,
                matched_user=None,
                similarity=0.0,
                granted=False,
                reason='invalid_request_id',
                extra={'message': 'request_id này thuộc phòng khác, không thể tái sử dụng.'},
            ),
            status=403,
        )

    # Idempotent theo request_id nếu Pi retry cùng 1 request_id tại chính phòng này
    existing = AccessEvent.objects.select_related('matched_user').filter(request_id=request_id, hall=hall).first()
    if existing:
        granted = existing.result == 'GRANTED'
        reason_map = {
            'GRANTED': 'authorized',
            'UNKNOWN_FACE': 'unknown_face',
            'NO_FACE': 'no_face',
            'DENIED_NO_MEETING': 'no_active_meeting',
            'DENIED_NOT_INVITED': 'not_invited',
            'DENIED_NOT_ACCEPTED': 'invite_not_accepted',
        }
        return JsonResponse(
            _format_v2_recognition_response(
                request_id=request_id,
                matched_user=existing.matched_user,
                similarity=existing.similarity,
                granted=granted,
                reason=reason_map.get(existing.result, 'denied'),
                extra={'event_id': existing.id, 'result': existing.result},
            ),
            status=200,
        )

    active_booking = _find_active_booking_for_hall(hall)

    uploaded_image = request.FILES.get('image') or request.FILES.get('file')

    query_vector = None
    snapshot_file = None
    raw_img_bytes = None

    try:
        if uploaded_image:
            raw_img_bytes = uploaded_image.read()
            snapshot_file = ContentFile(raw_img_bytes, name=uploaded_image.name or 'door_scan.jpg')
            # Pi đã cắt & align 112x112 sẵn -> crop_face=False để Hugging Face chỉ embedding
            query_vector = extract_single_embedding(
                raw_img_bytes,
                filename=uploaded_image.name or 'door_scan.jpg',
                crop_face=False,
            )
        else:
            return JsonResponse(
                _format_v2_recognition_response(
                    request_id=request_id,
                    matched_user=None,
                    similarity=0.0,
                    granted=False,
                    reason='missing_image',
                    extra={'message': 'Vui lòng gửi kèm file ảnh khuôn mặt (image).'},
                ),
                status=400,
            )

    except FaceExtractionError as exc:
        event = AccessEvent.objects.create(
            request_id=request_id,
            hall=hall,
            booking=active_booking,
            result='NO_FACE',
        )
        return JsonResponse(
            _format_v2_recognition_response(
                request_id=request_id,
                matched_user=None,
                similarity=0.0,
                granted=False,
                reason='no_face',
                extra={'event_id': event.id, 'result': 'NO_FACE', 'message': str(exc)},
            ),
            status=200,
        )

    match_res = match_face_vector(query_vector)
    matched_user = match_res['user']
    similarity = match_res['similarity']

    # 1. Không khớp bất kỳ ai trong DB -> Người lạ (unknown_face)
    if not matched_user:
        stranger_storage_url = None
        try:
            source_bytes = raw_img_bytes if raw_img_bytes is not None else snapshot_file
            if source_bytes:
                stranger_storage_url = upload_stranger_snapshot(source_bytes, hall_id=hall.id)
        except Exception:
            pass

        event = AccessEvent.objects.create(
            request_id=request_id,
            hall=hall,
            booking=active_booking,
            matched_user=None,
            similarity=similarity,
            result='UNKNOWN_FACE',
            snapshot=None if stranger_storage_url else snapshot_file,
            snapshot_url=stranger_storage_url,
        )
        notify_stranger_alert(event)

        return JsonResponse(
            _format_v2_recognition_response(
                request_id=request_id,
                matched_user=None,
                similarity=similarity,
                granted=False,
                reason='unknown_face',
                extra={
                    'event_id': event.id,
                    'result': 'UNKNOWN_FACE',
                    'snapshot_url': stranger_storage_url,
                    'message': 'Cảnh báo: Không nhận diện được khuôn mặt trong hệ thống! Không cấp quyền mở cửa.',
                },
            ),
            status=200,
        )

    # 2. Nhận diện được người -> Kiểm tra quyền vào phòng họp
    is_allowed = False
    deny_result = None
    deny_reason_code = 'denied'

    if matched_user.role == 'Admin':
        is_allowed = True
    elif not active_booking:
        deny_result = 'DENIED_NO_MEETING'
        deny_reason_code = 'no_active_meeting'
    elif active_booking.user_id == matched_user.id:
        is_allowed = True
    else:
        participant = MeetingParticipant.objects.filter(
            booking=active_booking,
            user=matched_user,
        ).first()
        if not participant:
            deny_result = 'DENIED_NOT_INVITED'
            deny_reason_code = 'not_invited'
        elif participant.invite_status != 'ACCEPTED':
            deny_result = 'DENIED_NOT_ACCEPTED'
            deny_reason_code = 'invite_not_accepted'
        else:
            is_allowed = True

    if not is_allowed:
        guest_storage_url = None
        try:
            source_bytes = raw_img_bytes if raw_img_bytes is not None else snapshot_file
            if source_bytes:
                guest_storage_url = upload_stranger_snapshot(source_bytes, hall_id=hall.id)
        except Exception:
            pass

        event = AccessEvent.objects.create(
            request_id=request_id,
            hall=hall,
            booking=active_booking,
            matched_user=matched_user,
            similarity=similarity,
            result=deny_result or 'DENIED_NOT_INVITED',
            snapshot=None if guest_storage_url else snapshot_file,
            snapshot_url=guest_storage_url,
        )
        notify_stranger_alert(event)

        reason_msg = {
            'DENIED_NO_MEETING': f'Xin chào {matched_user.fullname}, hiện phòng {hall.name} không có lịch họp đã duyệt.',
            'DENIED_NOT_INVITED': f'Xin chào {matched_user.fullname}, bạn không có trong danh sách cuộc họp này.',
            'DENIED_NOT_ACCEPTED': f'Xin chào {matched_user.fullname}, bạn chưa bấm Đồng ý (Accept) lời mời họp trên Web.',
        }.get(deny_result, 'Không có quyền vào phòng.')

        return JsonResponse(
            _format_v2_recognition_response(
                request_id=request_id,
                matched_user=matched_user,
                similarity=similarity,
                granted=False,
                reason=deny_reason_code,
                extra={
                    'event_id': event.id,
                    'result': deny_result,
                    'message': reason_msg,
                },
            ),
            status=200,
        )

    # 3. Hợp lệ -> Cấp quyền mở cửa nội bộ cho Pi/ESP32. KHÔNG tăng occupancy tại đây!
    event = AccessEvent.objects.create(
        request_id=request_id,
        hall=hall,
        booking=active_booking,
        matched_user=matched_user,
        similarity=similarity,
        result='GRANTED',
    )

    return JsonResponse(
        _format_v2_recognition_response(
            request_id=request_id,
            matched_user=matched_user,
            similarity=similarity,
            granted=True,
            reason='authorized',
            extra={
                'event_id': event.id,
                'result': 'GRANTED',
                'message': (
                    f"Xác thực thành công {matched_user.fullname}! "
                    f"Đã cấp quyền mở cửa nội bộ (chờ cảm biến hồng ngoại xác nhận người bước vào)."
                ),
            },
        ),
        status=200,
    )


@csrf_exempt
def api_node_config(request):
    hall, node = _get_node_or_hall_from_request(request)
    if not hall:
        return JsonResponse({'error': 'Unauthorized Node Token'}, status=401)

    node, config = ensure_hall_iot_setup(hall)
    devices = hall.iot_devices.all()

    return JsonResponse({
        'node': {
            'id': node.id,
            'name': node.name,
            'room_id': node.effective_room_id,
            'device_id': node.effective_device_id,
            'mqtt_topic_prefix': node.topic_prefix,
            'hall_id': hall.id,
            'hall_name': hall.name,
            'auto_mode': hall.auto_mode,
            'occupancy': hall.occupancy,
        },
        'automation': {
            'empty_timeout_minutes': settings.IOT_EMPTY_ROOM_TIMEOUT_MINUTES,
            'temp_threshold': config.temp_threshold,
            'temp_step_percent': config.temp_step_percent,
            'fan_rules': config.fan_rules,
        },
        'devices': [
            {
                'code': d.code,
                'name': d.name,
                'type': d.device_type,
                'state': d.state,
                'desired_state': d.desired_state,
                'reported_state': d.reported_state,
            }
            for d in devices
        ],
    })


@csrf_exempt
def api_sim_occupancy(request):
    """
    Endpoint giả lập sự kiện MQTT `occupancy/events` (person_entered / person_exited) từ Web Demo UI.
    """
    if request.method != 'POST':
        return JsonResponse({'error': 'Method not allowed'}, status=405)

    hall, node = _get_node_or_hall_from_request(request)
    if not hall:
        return JsonResponse({'error': 'Unauthorized'}, status=401)

    direction = (request.POST.get('direction') or 'in').strip().lower()
    ev_type = 'person_entered' if direction == 'in' else 'person_exited'
    person_id = request.POST.get('person_id') or None
    req_id = request.POST.get('recognition_request_id') or None

    payload = {
        'event_id': f"occ_sim_{uuid.uuid4().hex[:10]}",
        'room_id': node.effective_room_id,
        'type': ev_type,
        'direction': direction,
        'delta': 1 if direction == 'in' else -1,
        'person_id': person_id if direction == 'in' else None,
        'recognition_request_id': req_id if direction == 'in' else None,
        'source': 'web_simulator_ir_confirmed',
        'occurred_at': timezone.now().isoformat(),
    }
    res = handle_occupancy_event_payload(hall, node, payload)

    if request.headers.get('Accept') == 'application/json' or request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'ok': True, **res})

    if direction == 'in':
        messages.success(request, f"Đã xác nhận 1 người VÀO phòng {hall.name}. Sĩ số hiện tại: {res['occupancy']}.")
    else:
        if res['is_anomaly']:
            messages.warning(request, f"Phát hiện bất thường: nhận lượt RA khi phòng {hall.name} đang có 0 người.")
        else:
            messages.info(request, f"Đã xác nhận 1 người RA khỏi phòng {hall.name}. Sĩ số hiện tại: {res['occupancy']}.")
    return redirect(request.META.get('HTTP_REFERER', 'dashboard'))


@csrf_exempt
def api_door_exit(request):
    """Giữ alias cho nút giả lập người đi ra."""
    if request.method != 'POST':
        return JsonResponse({'error': 'Method not allowed'}, status=405)

    hall, node = _get_node_or_hall_from_request(request)
    if not hall:
        return JsonResponse({'error': 'Unauthorized Node Token'}, status=401)

    payload = {
        'event_id': f"occ_exit_{uuid.uuid4().hex[:10]}",
        'room_id': node.effective_room_id,
        'type': 'person_exited',
        'direction': 'out',
        'delta': -1,
        'person_id': None,
        'recognition_request_id': None,
        'source': request.POST.get('source', 'infrared_sequence_confirmed'),
        'occurred_at': timezone.now().isoformat(),
    }
    res = handle_occupancy_event_payload(hall, node, payload)

    if request.headers.get('Accept') == 'application/json' or _extract_bearer_token(request):
        return JsonResponse({
            'ok': True,
            'hall_id': hall.id,
            'occupancy': res['occupancy'],
            'is_anomaly': res['is_anomaly'],
        })

    messages.info(request, f"Đã xác nhận 1 người đi ra khỏi phòng {hall.name}. Sĩ số hiện tại: {res['occupancy']}.")
    return redirect(request.META.get('HTTP_REFERER', 'dashboard'))


@csrf_exempt
def api_telemetry_push(request):
    """
    Giả lập nhận gói tin cảm biến (`temperature_c`, `humidity`, `fire_detected`) từ Web Demo UI.
    """
    if request.method != 'POST':
        return JsonResponse({'error': 'Method not allowed'}, status=405)

    hall, node = _get_node_or_hall_from_request(request)
    if not hall:
        return JsonResponse({'error': 'Unauthorized Node Token'}, status=401)

    try:
        payload = json.loads(request.body.decode('utf-8')) if request.content_type == 'application/json' else request.POST
        temp = float(payload.get('temperature_c', payload.get('temperature', 26.5)))
        hum = float(payload.get('humidity', 60.0))
        fire_raw = payload.get('fire_detected', False)
        fire_detected = str(fire_raw).lower() in ('true', '1', 'on', 'yes')
    except Exception as exc:
        return JsonResponse({'error': f'Invalid payload: {exc}'}, status=400)

    res = handle_sensors_payload(
        hall,
        node,
        {'temperature_c': temp, 'humidity': hum, 'fire_detected': fire_detected},
        force_db_save=True,
    )

    if request.headers.get('Accept') == 'application/json' or _extract_bearer_token(request) or request.content_type == 'application/json':
        return JsonResponse({'ok': True, **res})

    if fire_detected:
        messages.error(request, f"CẢNH BÁO CHÁY tại {hall.name}! Nhiệt độ: {temp}°C - Độ ẩm: {hum}%.")
    else:
        messages.success(request, f"Đã cập nhật cảm biến phòng {hall.name}: {temp}°C - {hum}%.")
    return redirect(request.META.get('HTTP_REFERER', 'dashboard'))


def _extract_level_dict(d):
    if not isinstance(d, dict):
        return None
    if d.get('level') is not None:
        return int(d['level'])
    if d.get('value') is not None:
        return int(d['value'])
    if d.get('speed') is not None:
        return int(d['speed'])
    return None


def build_hall_live_state(hall, include_logs=False):
    """
    Trả về snapshot trạng thái thực tế của phòng IoT để đồng bộ realtime lên giao diện Web.
    Không bao giờ bịa thông số cảm biến giả nếu chưa có dữ liệu từ Raspberry Pi.
    """
    hall_fresh = (
        Hall.objects.select_related('node', 'automation_config')
        .prefetch_related('iot_devices')
        .filter(id=hall.id)
        .first()
    ) or hall

    try:
        node = hall_fresh.node
    except Exception:
        node = None

    devices = {d.code: d for d in hall_fresh.iot_devices.all()}
    light = devices.get('light')
    fan = devices.get('fan')
    dht_dev = devices.get('dht_sensor')
    fire_dev = devices.get('fire_sensor')

    node_online = bool(node and node.is_online)

    dht_state = (dht_dev.state or {}) if dht_dev else {}
    fire_state = (fire_dev.state or {}) if fire_dev else {}

    if node_online:
        temp = dht_state.get('temperature')
        hum = dht_state.get('humidity')
        fire = bool(fire_state.get('fire_detected', False))

        light_level = _extract_level_dict(light.state if light else None) or 0
        light_desired = _extract_level_dict(light.desired_state if light else None)
        light_reported = _extract_level_dict(light.reported_state if light else None)

        fan_level = _extract_level_dict(fan.state if fan else None) or 0
        fan_desired = _extract_level_dict(fan.desired_state if fan else None)
        fan_reported = _extract_level_dict(fan.reported_state if fan else None)
    else:
        # Khi trạm Offline: tuyệt đối không lấy lại số đo cũ trong DB làm dữ liệu hiển thị hiện tại
        temp = None
        hum = None
        fire = None
        light_level = None
        light_desired = None
        light_reported = None
        fan_level = None
        fan_desired = None
        fan_reported = None

    data = {
        'hall_id': hall_fresh.id,
        'hall_name': hall_fresh.name,
        'auto_mode': hall_fresh.auto_mode,
        'occupancy': hall_fresh.occupancy if node_online else None,
        'capacity': hall_fresh.capacity,
        'node_online': node_online,
        'room_id': node.effective_room_id if node else None,
        'last_seen': timezone.localtime(node.last_seen).strftime('%H:%M:%S %d/%m') if (node and node.last_seen) else None,
        'light_level': light_level,
        'light_desired': light_desired,
        'light_reported': light_reported,
        'fan_level': fan_level,
        'fan_desired': fan_desired,
        'fan_reported': fan_reported,
        'temperature': round(float(temp), 1) if temp is not None else None,
        'humidity': round(float(hum), 0) if hum is not None else None,
        'fire_detected': fire,
        'server_time': timezone.localtime(timezone.now()).strftime('%H:%M:%S'),
    }

    if include_logs:
        cmds = list(
            DeviceCommand.objects.filter(device__hall=hall_fresh)
            .select_related('device')
            .order_by('-created_at')[:10]
        )
        data['recent_commands'] = [
            {
                'id': c.id,
                'command_id': c.command_id or str(c.id),
                'device_code': c.device.code,
                'action': c.action,
                'value': (c.payload or {}).get('value') if isinstance(c.payload, dict) else None,
                'source': c.source,
                'status': c.status,
                'created_at': timezone.localtime(c.created_at).strftime('%H:%M:%S'),
            }
            for c in cmds
        ]

        occ_list = list(
            OccupancyEvent.objects.filter(hall=hall_fresh)
            .select_related('person')
            .order_by('-occurred_at')[:8]
        )
        data['recent_occupancy'] = [
            {
                'id': o.id,
                'event_type': o.event_type,
                'delta': o.delta,
                'person_name': o.person.fullname if o.person else None,
                'is_anomaly': o.is_anomaly,
                'occurred_at': timezone.localtime(o.occurred_at).strftime('%H:%M:%S %d/%m'),
            }
            for o in occ_list
        ]

    return data


@login_required
def api_hall_live_state(request, hall_id):
    hall = get_object_or_404(Hall, id=hall_id)
    if not hall_supports_iot(hall):
        return JsonResponse({'ok': False, 'has_iot': False}, status=404)
    can_ctrl = _can_user_control_hall(request.user, hall)
    return JsonResponse({
        'ok': True,
        'has_iot': True,
        'can_control': can_ctrl,
        'live': build_hall_live_state(hall, include_logs=can_ctrl),
    })


@login_required
def api_iot_live_overview(request):
    halls = list(
        Hall.objects.filter(Q(id=1) | Q(node__isnull=False) | Q(iot_devices__isnull=False))
        .distinct()
        .order_by('id')
    )
    rooms = [build_hall_live_state(h, include_logs=False) for h in halls]
    devices_snapshot = [
        {
            'id': d.id,
            'hall_id': d.hall_id,
            'code': d.code,
            'device_type': d.device_type,
            'is_online': d.is_online,
            'node_online': bool(d.node.is_online) if d.node else False,
            'state': d.state or {},
            'desired_state': d.desired_state or {},
            'reported_state': d.reported_state or {},
        }
        for d in IoTDevice.objects.select_related('node').filter(hall__in=halls).order_by('hall_id', 'code')
    ]
    return JsonResponse({
        'ok': True,
        'rooms': rooms,
        'devices': devices_snapshot,
    })


@login_required
def iot_dashboard_overview(request):
    room1 = Hall.objects.filter(id=1).first()
    if room1:
        ensure_hall_iot_setup_if_needed(room1)

    halls = list(
        Hall.objects.filter(Q(id=1) | Q(node__isnull=False) | Q(iot_devices__isnull=False))
        .distinct()
        .select_related('node', 'automation_config')
        .prefetch_related('iot_devices')
        .order_by('id')
    )
    now = timezone.now()

    bookings_by_hall = {}
    if halls:
        for b in (
            Booking.objects.filter(
                hall__in=halls,
                status='Duyệt',
                end_at__gte=now - timedelta(hours=2),
            )
            .select_related('user')
            .order_by('start_at')
        ):
            bookings_by_hall.setdefault(b.hall_id, []).append(b)

    is_admin = request.user.role == 'Admin'
    hall_cards = []
    for h in halls:
        live = build_hall_live_state(h, include_logs=False)
        try:
            node = h.node
        except Exception:
            node = None
        try:
            config = h.automation_config
        except Exception:
            config = None
        devices = {d.code: d for d in h.iot_devices.all()}

        h_bookings = bookings_by_hall.get(h.id, [])
        active_host_booking = next(
            (b for b in h_bookings if b.user_id == request.user.id and b.start_at <= now + timedelta(minutes=30) and b.end_at >= now),
            None,
        )
        active_booking = active_host_booking or next(
            (b for b in h_bookings if b.start_at <= now + timedelta(minutes=30) and b.end_at >= now),
            None,
        ) or (h_bookings[0] if h_bookings else None)
        can_control = is_admin or (active_host_booking is not None)

        hall_cards.append({
            'hall': h,
            'node': node,
            'config': config,
            'devices': devices,
            'light_level': live['light_level'],
            'fan_level': live['fan_level'],
            'temperature': live['temperature'],
            'humidity': live['humidity'],
            'fire_detected': live['fire_detected'],
            'active_booking': active_booking,
            'can_control': can_control,
        })

    return render(request, 'iot/dashboard.html', {
        'hall_cards': hall_cards,
    })


@login_required
def iot_hall_detail(request, hall_id):
    hall = get_object_or_404(
        Hall.objects.select_related('node', 'automation_config').prefetch_related('equipments', 'iot_devices'),
        id=hall_id,
    )
    has_iot = hall_supports_iot(hall)
    node, config = ensure_hall_iot_setup_if_needed(hall) if has_iot else (None, None)
    now = timezone.now()

    hall_approved_bookings = list(
        hall.bookings.filter(status='Duyệt', end_at__gte=now).select_related('user').order_by('start_at')[:20]
    )
    active_window_bookings = list(
        hall.bookings.filter(status='Duyệt', end_at__gte=now - timedelta(hours=2))
        .select_related('user')
        .order_by('start_at')
    )
    active_host_booking = next(
        (b for b in active_window_bookings if b.user_id == request.user.id and b.start_at <= now + timedelta(minutes=30) and b.end_at >= now),
        None,
    )
    upcoming_host_booking = next(
        (b for b in active_window_bookings if b.user_id == request.user.id and b.start_at > now + timedelta(minutes=30)),
        None,
    )
    can_control = has_iot and ((request.user.role == 'Admin') or (active_host_booking is not None))
    active_booking = active_host_booking or next(
        (b for b in active_window_bookings if b.start_at <= now + timedelta(minutes=30) and b.end_at >= now),
        None,
    ) or (active_window_bookings[0] if active_window_bookings else None)

    unlock_time = None
    if has_iot and upcoming_host_booking:
        unlock_time = upcoming_host_booking.start_at - timedelta(minutes=30)

    is_json = request.headers.get('Accept') == 'application/json' or request.GET.get('format') == 'json'

    if not has_iot:
        if is_json:
            return JsonResponse({
                'hall': {
                    'id': hall.id,
                    'name': hall.name,
                    'capacity': hall.capacity,
                    'location': hall.location or 'Tòa nhà chính',
                    'status': hall.status,
                    'image_url': hall.get_image_url,
                    'description': hall.description or '',
                    'node_online': False,
                },
                'can_control': False,
                'checked_in': AttendanceLog.objects.filter(
                    user=request.user, booking__hall=hall, booking__status='Duyệt',
                    booking__end_at__gt=now, check_in_at__lte=now, check_out_at__isnull=True,
                ).exists(),
                'equipments': [
                    {'id': eq.id, 'name': eq.name, 'type': eq.type, 'status': bool(eq.status)}
                    for eq in hall.equipments.all()
                ],
                'sensors': {
                    'temperature': None,
                    'humidity': None,
                    'fire_detected': False,
                    'occupancy': None,
                },
                'light_level': None,
                'fan_level': None,
                'commands': [],
                'alerts': [],
                'schedule': [
                    {
                        'id': b.id,
                        'title': b.title,
                        'host': getattr(b.user, 'fullname', '') or b.user.username,
                        'start_at': timezone.localtime(b.start_at).strftime('%H:%M %d/%m'),
                        'end_at': timezone.localtime(b.end_at).strftime('%H:%M %d/%m'),
                        'start_iso': timezone.localtime(b.start_at).isoformat(),
                        'end_iso': timezone.localtime(b.end_at).isoformat(),
                    }
                    for b in hall_approved_bookings
                ],
            })
        return render(request, 'iot/hall_detail.html', {
            'hall': hall,
            'has_iot': False,
            'node': None,
            'config': None,
            'can_control': False,
            'active_booking': active_booking,
            'active_host_booking': active_host_booking,
            'upcoming_host_booking': None,
            'unlock_time': None,
            'hall_approved_bookings': hall_approved_bookings,
        })

    live = build_hall_live_state(hall, include_logs=False)
    devices = {d.code: d for d in hall.iot_devices.all()}
    light = devices.get('light')
    fan = devices.get('fan')

    is_node_online = bool(node and node.is_online)
    recent_readings = list(hall.sensor_readings.order_by('-created_at')[:20])[::-1] if is_node_online else []
    chart_labels = [timezone.localtime(r.created_at).strftime('%H:%M:%S') for r in recent_readings]
    chart_temps = [r.temperature for r in recent_readings]
    chart_hums = [r.humidity for r in recent_readings]

    is_admin = request.user.role == 'Admin'
    recent_commands = list(DeviceCommand.objects.filter(device__hall=hall).select_related('device', 'issued_by').order_by('-created_at')[:10]) if (can_control and is_admin) else []
    if is_admin:
        recent_alerts = list(IoTAlert.objects.filter(hall=hall).order_by('-detected_at')[:6])
    elif can_control and active_host_booking:
        recent_alerts = list(
            IoTAlert.objects.filter(
                hall=hall,
                detected_at__gte=active_host_booking.start_at - timedelta(minutes=30),
                detected_at__lte=active_host_booking.end_at,
            ).order_by('-detected_at')[:6]
        )
    else:
        recent_alerts = []
    recent_occupancy = OccupancyEvent.objects.filter(hall=hall).select_related('person')[:8] if can_control else []

    if is_json:
        json_light_level = live['light_level']
        if json_light_level is None and light:
            json_light_level = _extract_level_dict(light.state)
            if json_light_level is None:
                json_light_level = _extract_level_dict(light.desired_state)

        json_fan_level = live['fan_level']
        if json_fan_level is None and fan:
            json_fan_level = _extract_level_dict(fan.state)
            if json_fan_level is None:
                json_fan_level = _extract_level_dict(fan.desired_state)

        return JsonResponse({
            'hall': {
                'id': hall.id,
                'name': hall.name,
                'capacity': hall.capacity,
                'location': hall.location or 'Tòa nhà chính',
                'status': hall.status,
                'image_url': hall.get_image_url,
                'description': hall.description or '',
                'node_online': is_node_online,
            },
            'can_control': can_control,
            'checked_in': AttendanceLog.objects.filter(
                user=request.user, booking__hall=hall, booking__status='Duyệt',
                booking__end_at__gt=now, check_in_at__lte=now, check_out_at__isnull=True,
            ).exists(),
            'equipments': [
                {
                    'id': eq.id,
                    'name': eq.name,
                    'type': eq.type,
                    'status': bool(eq.status),
                }
                for eq in hall.equipments.all()
            ],
            'sensors': {
                'temperature': live['temperature'],
                'humidity': live['humidity'],
                'fire_detected': bool(live['fire_detected']) if live['fire_detected'] is not None else False,
                'occupancy': live['occupancy'],
            },
            'light_level': json_light_level,
            'fan_level': json_fan_level,
            'commands': [
                {
                    'id': cmd.id,
                    'device': cmd.device.code if cmd.device else '',
                    'action': cmd.action,
                    'payload': cmd.payload,
                    'status': cmd.status,
                    'source': cmd.get_source_display() if hasattr(cmd, 'get_source_display') else cmd.source,
                    'created_at': timezone.localtime(cmd.created_at).strftime('%H:%M:%S %d/%m'),
                }
                for cmd in recent_commands
            ],
            'alerts': [
                {
                    'id': alt.id,
                    'alert_type': alt.alert_type,
                    'severity': alt.severity,
                    'message': alt.message,
                    'detected_at': timezone.localtime(alt.detected_at).strftime('%H:%M:%S %d/%m'),
                    'is_resolved': alt.is_resolved,
                }
                for alt in recent_alerts
            ],
            'schedule': [
                {
                    'id': b.id,
                    'title': b.title,
                    'host': getattr(b.user, 'fullname', '') or b.user.username,
                    'start_at': timezone.localtime(b.start_at).strftime('%H:%M %d/%m'),
                    'end_at': timezone.localtime(b.end_at).strftime('%H:%M %d/%m'),
                    'start_iso': timezone.localtime(b.start_at).isoformat(),
                    'end_iso': timezone.localtime(b.end_at).isoformat(),
                }
                for b in hall_approved_bookings
            ],
        })

    return render(request, 'iot/hall_detail.html', {
        'hall': hall,
        'has_iot': True,
        'node': node,
        'config': config,
        'light': light,
        'fan': fan,
        'light_level': live['light_level'],
        'light_desired': live['light_desired'],
        'light_reported': live['light_reported'],
        'fan_level': live['fan_level'],
        'fan_desired': live['fan_desired'],
        'fan_reported': live['fan_reported'],
        'latest_temp': live['temperature'],
        'latest_hum': live['humidity'],
        'fire_detected': live['fire_detected'],
        'chart_labels_json': json.dumps(chart_labels),
        'chart_temps_json': json.dumps(chart_temps),
        'chart_hums_json': json.dumps(chart_hums),
        'recent_commands': recent_commands,
        'recent_alerts': recent_alerts,
        'recent_occupancy': recent_occupancy,
        'active_booking': active_booking,
        'active_host_booking': active_host_booking,
        'upcoming_host_booking': upcoming_host_booking,
        'unlock_time': unlock_time,
        'hall_approved_bookings': hall_approved_bookings,
        'can_control': can_control,
    })


@login_required
def iot_device_control(request, hall_id):
    hall = get_object_or_404(Hall, id=hall_id)
    is_json = (
        request.headers.get('Accept') == 'application/json'
        or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
        or request.GET.get('format') == 'json'
        or request.content_type == 'application/json'
    )

    if not hall_supports_iot(hall):
        err = 'Phòng họp này không lắp đặt hệ thống điều khiển IoT.'
        if is_json:
            return JsonResponse({'ok': False, 'error': err}, status=400)
        messages.error(request, err)
        return redirect('iot_hall_detail', hall_id=hall.id)

    if not _can_user_control_hall(request.user, hall):
        if is_json:
            return JsonResponse(
                {'ok': False, 'error': 'Bạn chỉ có quyền điều khiển thiết bị trong khung giờ cuộc họp của mình (sớm tối đa 30 phút)!'},
                status=403,
            )
        messages.error(request, 'Chỉ Người chủ trì cuộc họp (trong khung giờ họp, sớm tối đa 30 phút) hoặc Admin mới được điều khiển thiết bị IoT!')
        return redirect('iot_hall_detail', hall_id=hall.id)

    ensure_hall_iot_setup(hall)
    node = RaspberryNode.objects.filter(hall=hall).first()
    if not node or not node.is_online:
        err = f'Trạm IoT ({node.effective_room_id if node else "room-01"}) đang Offline — không nhận được kết nối từ Raspberry Pi!'
        if is_json:
            return JsonResponse({'ok': False, 'error': err, 'live': build_hall_live_state(hall, include_logs=True)}, status=400)
        messages.error(request, err)
        return redirect('iot_hall_detail', hall_id=hall.id)

    if request.method == 'POST':
        post_data = request.POST
        if is_json and request.content_type == 'application/json' and request.body:
            try:
                post_data = json.loads(request.body.decode('utf-8'))
            except Exception:
                pass

        cmd_type = post_data.get('cmd_type')

        if cmd_type == 'toggle_auto_mode':
            hall.auto_mode = not hall.auto_mode
            hall.save(update_fields=['auto_mode'])
            if hall.auto_mode:
                evaluate_hall_automation(hall)
            msg = f"Đã {'BẬT' if hall.auto_mode else 'TẮT'} chế độ Tự động hóa cảm biến cho {hall.name}."

        elif cmd_type == 'set_light_level':
            dev = get_object_or_404(IoTDevice, hall=hall, code='light')
            level = max(0, min(100, int(post_data.get('level', 0))))
            send_device_command(dev, 'set_level', {'value': level}, source='MANUAL', issued_by=request.user)
            msg = f"Đã gửi lệnh điều chỉnh Đèn chiếu sáng PWM thành {level}%."

        elif cmd_type == 'set_fan_level' or cmd_type == 'set_fan_speed':
            dev = get_object_or_404(IoTDevice, hall=hall, code='fan')
            level = max(0, min(100, int(post_data.get('level', post_data.get('speed', 0)))))
            send_device_command(dev, 'set_level', {'value': level}, source='MANUAL', issued_by=request.user)
            msg = f"Đã gửi lệnh điều chỉnh Quạt Động cơ DC PWM thành {level}%."

        elif cmd_type == 'open_door' or cmd_type == 'unlock_door':
            err_msg = f"Phòng họp {hall.name} điều khiển cửa tự động trực tiếp tại Raspberry Pi (không điều khiển qua Web/App)."
            if is_json:
                return JsonResponse({'ok': False, 'error': err_msg, 'live': build_hall_live_state(hall, include_logs=True)}, status=400)
            messages.error(request, err_msg)
            return redirect('iot_hall_detail', hall_id=hall.id)

        elif cmd_type == 'update_config':
            _, config = ensure_hall_iot_setup(hall)
            config.empty_timeout_minutes = max(1, int(post_data.get('empty_timeout_minutes', 3)))
            config.temp_threshold = float(post_data.get('temp_threshold', 25.0))
            config.temp_step_percent = max(1, int(post_data.get('temp_step_percent', 5)))
            config.save()
            evaluate_hall_automation(hall)
            msg = "Đã cập nhật thông số cấu hình Tự động hóa IoT."
        else:
            err_msg = f"Lệnh điều khiển '{cmd_type}' không hợp lệ hoặc không còn được hỗ trợ."
            if is_json:
                return JsonResponse({'ok': False, 'error': err_msg}, status=400)
            messages.error(request, err_msg)
            return redirect('iot_hall_detail', hall_id=hall.id)

        if is_json:
            return JsonResponse({
                'ok': True,
                'message': msg,
                'auto_mode': hall.auto_mode,
                'live': build_hall_live_state(hall, include_logs=True),
            })

        messages.success(request, msg)

    return redirect('iot_hall_detail', hall_id=hall.id)


# ==============================================================================
# ADMIN QUẢN LÝ THIẾT BỊ IOT (NHÁNH 2 CỦA QUẢN LÝ THIẾT BỊ)
# ==============================================================================

@admin_required
def admin_iot_devices_list(request):
    hall_filter = request.GET.get('hall_id', '')
    type_filter = request.GET.get('device_type', '')

    room1 = Hall.objects.filter(id=1).first()
    if room1:
        ensure_hall_iot_setup_if_needed(room1)

    halls = list(
        Hall.objects.filter(Q(id=1) | Q(node__isnull=False) | Q(iot_devices__isnull=False))
        .distinct()
        .select_related('node')
        .order_by('id')
    )

    devices = IoTDevice.objects.select_related('hall', 'node').all()
    if hall_filter:
        devices = devices.filter(hall_id=hall_filter)
    if type_filter:
        devices = devices.filter(device_type=type_filter)

    devices = devices.order_by('hall__id', 'code')

    return render(request, 'admin/iot_devices/index.html', {
        'devices': devices,
        'halls': halls,
        'device_types': IoTDevice.DEVICE_TYPES,
        'current_hall': hall_filter,
        'current_type': type_filter,
    })


@admin_required
def admin_iot_device_create(request):
    if request.method == 'POST':
        form = IoTDeviceForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, 'Đã thêm thiết bị IoT mới vào phòng họp thành công!')
            return redirect('admin_iot_devices_list')
        else:
            for field, errors in form.errors.items():
                for err in errors:
                    messages.error(request, f'{err}')
    else:
        form = IoTDeviceForm()

    return render(request, 'admin/iot_devices/form.html', {
        'form': form,
        'is_edit': False,
    })


@admin_required
def admin_iot_device_edit(request, device_id):
    device = get_object_or_404(IoTDevice, id=device_id)
    if request.method == 'POST':
        form = IoTDeviceForm(request.POST, instance=device)
        if form.is_valid():
            form.save()
            messages.success(request, f'Đã cập nhật thiết bị IoT "{device.name}" ({device.code})!')
            return redirect('admin_iot_devices_list')
        else:
            for field, errors in form.errors.items():
                for err in errors:
                    messages.error(request, f'{err}')
    else:
        form = IoTDeviceForm(instance=device)

    return render(request, 'admin/iot_devices/form.html', {
        'form': form,
        'device': device,
        'is_edit': True,
    })


@admin_required
def admin_iot_device_delete(request, device_id):
    device = get_object_or_404(IoTDevice, id=device_id)
    if request.method == 'POST':
        name = f"{device.name} ({device.hall.name})"
        device.delete()
        messages.success(request, f'Đã xóa thiết bị IoT "{name}"!')
    return redirect('admin_iot_devices_list')


@login_required
def reports_dashboard_view(request):
    halls = list(Hall.objects.all().order_by('name'))

    booking_stats = Booking.objects.aggregate(
        total=Count('id'),
        approved=Count('id', filter=Q(status='Duyệt')),
    )
    total_meetings = booking_stats['total'] or 0
    approved_meetings = booking_stats['approved'] or 0

    attendance_stats = AttendanceLog.objects.aggregate(
        total=Count('id'),
        late=Count('id', filter=Q(is_late=True)),
    )
    total_logs = attendance_stats['total'] or 0
    late_logs = attendance_stats['late'] or 0
    on_time_logs = total_logs - late_logs

    access_stats = AccessEvent.objects.aggregate(
        strangers=Count('id', filter=Q(result='UNKNOWN_FACE')),
        granted=Count('id', filter=Q(result='GRANTED')),
    )
    stranger_events = access_stats['strangers'] or 0
    granted_events = access_stats['granted'] or 0

    booking_count_by_hall = {}
    booking_hours_by_hall = {}
    for b in Booking.objects.filter(status='Duyệt').only('hall_id', 'start_at', 'end_at'):
        booking_count_by_hall[b.hall_id] = booking_count_by_hall.get(b.hall_id, 0) + 1
        booking_hours_by_hall[b.hall_id] = booking_hours_by_hall.get(b.hall_id, 0.0) + b.duration_hours

    sensor_by_hall = {
        row['hall_id']: row
        for row in SensorReading.objects.values('hall_id').annotate(
            avg_temp=Avg('temperature'),
            avg_hum=Avg('humidity'),
        )
    }
    strangers_by_hall = {
        row['hall_id']: row['cnt']
        for row in AccessEvent.objects.filter(result='UNKNOWN_FACE')
        .values('hall_id')
        .annotate(cnt=Count('id'))
    }

    hall_stats = []
    hall_names = []
    hall_meeting_counts = []
    hall_avg_temps = []

    for h in halls:
        m_count = booking_count_by_hall.get(h.id, 0)
        total_hours = booking_hours_by_hall.get(h.id, 0.0)
        avg_sensor = sensor_by_hall.get(h.id) or {}
        raw_t = avg_sensor.get('avg_temp')
        raw_h = avg_sensor.get('avg_hum')
        avg_temp = round(raw_t, 1) if raw_t is not None else None
        avg_hum = round(raw_h, 1) if raw_h is not None else None
        strangers = strangers_by_hall.get(h.id, 0)

        hall_stats.append({
            'hall': h,
            'meetings_count': m_count,
            'total_hours': round(total_hours, 1),
            'avg_temp': avg_temp,
            'avg_hum': avg_hum,
            'stranger_count': strangers,
        })
        hall_names.append(h.name)
        hall_meeting_counts.append(m_count)
        hall_avg_temps.append(avg_temp if avg_temp is not None else 0)

    from django.core.paginator import Paginator
    attendance_records_qs = AttendanceLog.objects.select_related('booking', 'booking__hall', 'user').order_by('-check_in_at')
    paginator = Paginator(attendance_records_qs, 8)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    return render(request, 'reports/index.html', {
        'summary': {
            'total_meetings': total_meetings,
            'approved_meetings': approved_meetings,
            'total_checkins': total_logs,
            'late_checkins': late_logs,
            'on_time_checkins': on_time_logs,
            'punctuality_rate': round((on_time_logs / total_logs * 100), 1) if total_logs > 0 else 100.0,
            'stranger_events': stranger_events,
            'granted_events': granted_events,
        },
        'hall_stats': hall_stats,
        'attendance_records': page_obj,
        'page_obj': page_obj,
        'hall_names_json': json.dumps(hall_names),
        'hall_meeting_counts_json': json.dumps(hall_meeting_counts),
        'hall_avg_temps_json': json.dumps(hall_avg_temps),
    })


@login_required
def reports_export_excel(request):
    wb = openpyxl.Workbook()

    ws1 = wb.active
    ws1.title = "Thong_Ke_Phong_Hop"
    ws1.append(["ID", "Tên Phòng Họp", "Sức Chứa", "Số Cuộc Họp Đã Duyệt", "Số Người Hiện Tại", "Chế Độ Tự Động IoT"])
    for h in Hall.objects.all().order_by('id'):
        approved_cnt = h.bookings.filter(status='Duyệt').count()
        ws1.append([h.id, h.name, h.capacity, approved_cnt, h.occupancy, "Bật" if h.auto_mode else "Tắt"])

    ws2 = wb.create_sheet(title="Diem_Danh_Va_Di_Tre")
    ws2.append(["Cuộc Họp", "Phòng Họp", "Thành Viên", "Username", "Giờ Vào", "Giờ Ra", "Trạng Thái", "Số Phút Trễ", "Độ Khớp AI", "Lý Do Xin Phép"])
    for log in AttendanceLog.objects.select_related('booking', 'booking__hall', 'user').order_by('-check_in_at'):
        cin = timezone.localtime(log.check_in_at).strftime('%d/%m/%Y %H:%M:%S') if log.check_in_at else 'Vắng mặt'
        cout = timezone.localtime(log.check_out_at).strftime('%d/%m/%Y %H:%M:%S') if log.check_out_at else ('Đang trong phòng' if log.check_in_at else '-')
        status_txt = f"ĐI TRỄ ({log.late_minutes} phút)" if log.is_late else ("Đúng giờ" if log.check_in_at else "Vắng mặt")
        ws2.append([
            log.booking.title,
            log.booking.hall.name,
            log.user.fullname,
            log.user.username,
            cin,
            cout,
            status_txt,
            log.late_minutes,
            round(log.similarity, 4),
            log.reason or '',
        ])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    response = HttpResponse(
        buf.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = 'attachment; filename="SpaceBook_IoT_Report.xlsx"'
    return response
