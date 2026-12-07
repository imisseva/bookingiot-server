import uuid
from datetime import timedelta, timezone as dt_timezone
from django.conf import settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from apps.notifications.services import push_websocket_group
from .models import IoTDevice, DeviceCommand, AutomationConfig
from apps.bookings.models import Booking, AttendanceLog
from .mqtt_client import publish_mqtt


def hall_supports_iot(hall):
    """
    Chỉ phòng `room-01` (hall.id == 1) hoặc phòng đã được gắn RaspberryNode / thiết bị thực tế
    mới sử dụng hệ thống điều khiển IoT. Không tự sinh thiết bị cho các phòng họp thông thường khác.
    """
    if not hall:
        return False
    if hall.id == 1:
        return True
    try:
        if hall.node is not None:
            return True
    except Exception:
        pass
    from .models import RaspberryNode
    return RaspberryNode.objects.filter(hall=hall).exists()


def ensure_hall_iot_setup(hall):
    """
    Đảm bảo phòng IoT (room-01) có đầy đủ cấu hình theo Giao thức v2.0:
    - 1 RaspberryNode (room_id='room-01', device_id='pi-room-01', mqtt_topic_prefix='room/01')
    - 1 AutomationConfig
    - Đúng 4 thiết bị IoT (KHÔNG có chốt cửa trên Web — cửa điều khiển hoàn toàn tại Raspberry Pi):
      + Đèn PWM (`light`, level 0-100%)
      + Quạt DC PWM (`fan`, level 0-100%)
      + Cảm biến Nhiệt độ & Độ ẩm (`dht_sensor`)
      + Cảm biến Báo cháy (`fire_sensor`)
    """
    from .models import RaspberryNode
    room_code = f"room-{hall.id:02d}"
    topic_prefix = f"room/{hall.id:02d}"

    node, _ = RaspberryNode.objects.get_or_create(
        hall=hall,
        defaults={
            'name': f"Rasp-Node-{hall.id:02d}",
            'room_id': room_code,
            'device_id': f"pi-{room_code}",
            'mqtt_topic_prefix': topic_prefix,
            'is_online': False,
            'last_seen': None,
            'firmware_version': '2.0.0',
        }
    )

    updated_fields = []
    if not node.room_id:
        node.room_id = room_code
        updated_fields.append('room_id')
    if not node.device_id:
        node.device_id = f"pi-{node.room_id}"
        updated_fields.append('device_id')
    if not node.mqtt_topic_prefix:
        node.mqtt_topic_prefix = topic_prefix
        updated_fields.append('mqtt_topic_prefix')
    if updated_fields:
        node.save(update_fields=updated_fields)

    config, _ = AutomationConfig.objects.get_or_create(
        hall=hall,
        defaults={
            'empty_timeout_minutes': settings.IOT_EMPTY_ROOM_TIMEOUT_MINUTES,
            'temp_threshold': 25.0,
            'temp_step_percent': 5,
        }
    )

    # Luôn đảm bảo không tồn tại thiết bị chốt cửa cũ trên Web
    IoTDevice.objects.filter(
        hall=hall,
        code__in=['door', 'door_1', 'door_lock', 'servo_door'],
    ).delete()

    default_devices = [
        (
            'light',
            'Đèn chiếu sáng PWM (0–100%)',
            'LIGHT_PWM',
            {'level': 0},
            {'pwm': 'esp32_light'},
        ),
        (
            'fan',
            'Quạt thông gió Động cơ DC (PWM 0–100%)',
            'FAN_DC',
            {'level': 0},
            {'pwm': 'esp32_fan'},
        ),
        (
            'dht_sensor',
            'Cảm biến Nhiệt độ & Độ ẩm',
            'DHT_SENSOR',
            {},
            {'uart': 'esp32_dht'},
        ),
        (
            'fire_sensor',
            'Cảm biến Báo cháy',
            'FIRE_SENSOR',
            {'fire_detected': False},
            {'uart': 'esp32_fire'},
        ),
    ]

    for code, name, dtype, default_state, pins in default_devices:
        IoTDevice.objects.get_or_create(
            hall=hall,
            code=code,
            defaults={
                'node': node,
                'name': name,
                'device_type': dtype,
                'state': default_state,
                'desired_state': default_state if dtype in ('LIGHT_PWM', 'FAN_DC') else {},
                'reported_state': default_state,
                'pin_config': pins,
                'is_online': True,
            }
        )

    return node, config


def ensure_hall_iot_setup_if_needed(hall):
    """
    Chỉ khởi tạo/kiểm tra thiết bị IoT cho `room-01` (hoặc phòng đã gắn Node thực tế).
    Các phòng khác trả về `(None, None)` và tuyệt đối không tự tạo thiết bị ảo.
    """
    if not hall_supports_iot(hall):
        return None, None

    try:
        node = hall.node
    except Exception:
        node = None

    try:
        config = hall.automation_config
    except Exception:
        config = None

    existing_codes = {d.code for d in hall.iot_devices.all()}
    has_legacy_door = bool(existing_codes & {'door', 'door_1', 'door_lock', 'servo_door'})
    if (
        node is not None
        and config is not None
        and {'light', 'fan', 'dht_sensor', 'fire_sensor'}.issubset(existing_codes)
        and not has_legacy_door
    ):
        return node, config

    return ensure_hall_iot_setup(hall)


def send_device_command(device, action, payload, source='MANUAL', issued_by=None):
    """
    Gửi lệnh điều khiển Quạt / Đèn PWM xuống Raspberry Pi qua MQTT (`room/<slug>/command`)
    theo đúng Đặc tả v2.0, đồng thời cập nhật `desired_state` và đẩy realtime lên Web Dashboard.
    """
    now = timezone.now()
    expire_seconds = int(getattr(settings, 'IOT_COMMAND_EXPIRE_SECONDS', 60))
    expires_at = now + timedelta(seconds=expire_seconds)
    cmd_uid = f"cmd_{uuid.uuid4().hex[:10]}"

    # Chuẩn hóa giá trị mức PWM (0 - 100)
    if 'value' in payload:
        level = max(0, min(100, int(payload['value'])))
    elif 'level' in payload:
        level = max(0, min(100, int(payload['level'])))
    elif 'speed' in payload:
        level = max(0, min(100, int(payload['speed'])))
    else:
        level = 100 if payload.get('on') else 0

    normalized_action = 'set_level' if action in ('set_level', 'set_speed', 'set_power') else action
    normalized_payload = {'value': level}

    cmd = DeviceCommand.objects.create(
        command_id=cmd_uid,
        device=device,
        action=normalized_action,
        payload=normalized_payload,
        source=source,
        issued_by=issued_by,
        status='SENT',
        expires_at=expires_at,
    )

    # Cập nhật desired_state và state hiển thị ngay trên UI (reported_state sẽ cập nhật khi ESP32/Pi trả result/state)
    device.desired_state = {'level': level, 'updated_at': now.isoformat(), 'source': source}
    device.state = {'level': level}
    device.save(update_fields=['desired_state', 'state', 'updated_at'])

    # Xác định Node & topic MQTT
    node = device.node
    if not node:
        node, _ = ensure_hall_iot_setup(device.hall)

    mqtt_topic = f"{node.topic_prefix}/command"
    mqtt_packet = {
        'command_id': cmd_uid,
        'room_id': node.effective_room_id,
        'device': device.code,
        'action': normalized_action,
        'value': level,
        'payload': normalized_payload,
        'source': 'auto' if source == 'AUTO' else 'web',
        'expires_at': expires_at.astimezone(dt_timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
    }
    publish_mqtt(mqtt_topic, mqtt_packet, qos=1, retain=False)

    # Đẩy cập nhật trạng thái lên giao diện Web Dashboard IoT ngay lập tức
    ui_packet = {
        'type': 'DEVICE_STATE_CHANGED',
        'hall_id': device.hall_id,
        'device_code': device.code,
        'device_name': device.name,
        'state': device.state,
        'desired_state': device.desired_state,
        'reported_state': device.reported_state,
        'source': source,
        'command_id': cmd_uid,
        'command': {
            'id': cmd.id,
            'command_id': cmd_uid,
            'device_code': device.code,
            'action': normalized_action,
            'value': level,
            'source': source,
            'status': cmd.status,
            'created_at': timezone.localtime(cmd.created_at).strftime('%H:%M:%S'),
        },
    }
    push_websocket_group(f"iot_hall_ui_{device.hall_id}", ui_packet)

    return cmd


def calculate_auto_fan_speed(occupancy, temperature, config):
    """
    Tính tốc độ quạt Động cơ DC (0 - 100%) dựa trên:
    1. Số người hiện tại trong phòng (occupancy)
    2. Nhiệt độ phòng từ cảm biến (temperature)
    """
    if occupancy <= 0:
        return 0

    base_speed = 40
    rules = config.fan_rules or []
    for rule in rules:
        min_p = int(rule.get('min_people', 1))
        max_p = int(rule.get('max_people', 999))
        if min_p <= occupancy <= max_p:
            base_speed = int(rule.get('base_speed', 40))
            break

    temp_diff = float(temperature) - float(config.temp_threshold)
    if temp_diff > 0:
        bonus = int(temp_diff * config.temp_step_percent)
        target_speed = min(100, base_speed + bonus)
    elif float(temperature) < 20.0:
        target_speed = max(20, base_speed - 20)
    else:
        target_speed = base_speed

    return max(0, min(100, target_speed))


def calculate_auto_light_level(occupancy, capacity):
    """
    Tính độ sáng Đèn PWM (0 - 100%) theo số lượng người trong phòng.
    """
    if occupancy <= 0:
        return 0
    if occupancy >= 6 or occupancy >= max(2, int(capacity * 0.4)):
        return 100
    return 70


def _voice_override_active(device):
    """Keep an acknowledged voice preference through short sensor updates."""
    desired = device.desired_state if device else None
    if not isinstance(desired, dict) or desired.get('source') != 'LLM':
        return False
    updated_at = parse_datetime(str(desired.get('updated_at') or ''))
    if updated_at is None or timezone.is_naive(updated_at):
        return False
    minutes = max(0, int(getattr(settings, 'IOT_VOICE_OVERRIDE_MINUTES', 10)))
    return timezone.now() - updated_at < timedelta(minutes=minutes)


def evaluate_hall_automation(hall, current_temp=None):
    """
    Bộ máy Tự động hóa IoT phía Backend (Automation Engine v2.0):
    - Nếu phòng không còn người (occupancy == 0): tự động đưa Đèn PWM -> 0% và Quạt PWM -> 0%.
    - Nếu phòng có người (occupancy > 0): tự động điều chỉnh Đèn PWM (70%/100%) và Quạt PWM theo sĩ số + nhiệt độ.
    """
    if not hall_supports_iot(hall):
        return {'executed': False, 'reason': 'Phòng không lắp đặt bộ điều khiển IoT', 'actions': []}

    _, config = ensure_hall_iot_setup(hall)

    if not hall.auto_mode:
        return {'executed': False, 'reason': 'Chế độ tự động (Auto Mode) đang tắt', 'actions': []}

    if current_temp is None:
        dht_dev = hall.iot_devices.filter(code='dht_sensor').first()
        if dht_dev and isinstance(dht_dev.state, dict) and dht_dev.state.get('temperature') is not None:
            current_temp = float(dht_dev.state['temperature'])
        else:
            latest_reading = hall.sensor_readings.first()
            current_temp = float(latest_reading.temperature) if latest_reading else config.temp_threshold

    devices = {d.code: d for d in hall.iot_devices.all()}
    light_dev = devices.get('light')
    fan_dev = devices.get('fan')
    actions_taken = []

    if hall.occupancy <= 0:
        if hall.empty_since is None:
            hall.empty_since = timezone.now()
            hall.save(update_fields=['empty_since'])
        elapsed = (timezone.now() - hall.empty_since).total_seconds() / 60.0
        should_turn_off = elapsed >= max(0, settings.IOT_EMPTY_ROOM_TIMEOUT_MINUTES)

        if should_turn_off:
            if light_dev and int((light_dev.state or {}).get('level', 0)) > 0:
                send_device_command(light_dev, 'set_level', {'value': 0}, source='AUTO')
                actions_taken.append("Tắt Đèn PWM (0%)")

            if fan_dev and int((fan_dev.state or {}).get('level', 0)) > 0:
                send_device_command(fan_dev, 'set_level', {'value': 0}, source='AUTO')
                actions_taken.append("Tắt Quạt DC (0%)")
    else:
        if light_dev and not _voice_override_active(light_dev):
            target_light = calculate_auto_light_level(hall.occupancy, hall.capacity)
            current_light = int((light_dev.state or {}).get('level', 0))
            if current_light != target_light:
                send_device_command(light_dev, 'set_level', {'value': target_light}, source='AUTO')
                actions_taken.append(f"Đèn PWM -> {target_light}%")

        if fan_dev and not _voice_override_active(fan_dev):
            target_speed = calculate_auto_fan_speed(hall.occupancy, current_temp, config)
            current_speed = int((fan_dev.state or {}).get('level', 0))
            if abs(target_speed - current_speed) >= 5 or (current_speed == 0 and target_speed > 0):
                send_device_command(fan_dev, 'set_level', {'value': target_speed}, source='AUTO')
                actions_taken.append(f"Quạt DC -> {target_speed}%")

    return {
        'executed': True,
        'occupancy': hall.occupancy,
        'temperature': current_temp,
        'actions': actions_taken,
    }


def _find_active_booking_for_automation(hall, now=None):
    now = now or timezone.now()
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


def handle_person_entered(hall, matched_user=None, source='infrared_sequence_confirmed', occurred_at=None):
    """
    Chỉ được gọi SAU KHI Raspberry Pi xác nhận chuỗi IR_OUT -> IR_IN (`person_entered` qua MQTT):
    1. Tăng `hall.occupancy` lên 1
    2. Ghi nhận điểm danh `AttendanceLog` (check_in_at, is_late) nếu có `matched_user` và cuộc họp đang diễn ra
    3. Kích hoạt Backend Automation (tự bật Đèn PWM & Quạt PWM)
    4. Đẩy cập nhật realtime lên Web Dashboard
    """
    ensure_hall_iot_setup(hall)
    now = occurred_at or timezone.now()
    active_booking = _find_active_booking_for_automation(hall, now=now)

    is_late = False
    late_minutes = 0
    if active_booking and matched_user:
        grace_deadline = active_booking.start_at + timedelta(minutes=active_booking.late_grace_minutes)
        if now > grace_deadline:
            is_late = True
            late_minutes = max(1, int((now - active_booking.start_at).total_seconds() // 60))

        log, created = AttendanceLog.objects.get_or_create(
            booking=active_booking,
            user=matched_user,
            defaults={
                'check_in_at': now,
                'is_late': is_late,
                'late_minutes': late_minutes,
            }
        )
        if not created and not log.check_in_at:
            log.check_in_at = now
            log.is_late = is_late
            log.late_minutes = late_minutes
            log.save()
        elif not created:
            if log.check_out_at:
                log.check_out_at = None
                log.save(update_fields=['check_out_at'])
            is_late = log.is_late
            late_minutes = log.late_minutes

    hall.occupancy += 1
    hall.last_occupied_at = now
    hall.empty_since = None
    hall.save(update_fields=['occupancy', 'last_occupied_at', 'empty_since'])

    auto_res = evaluate_hall_automation(hall)
    actions = auto_res.get('actions', [])

    if matched_user:
        ws_payload = {
            'type': 'ATTENDANCE_CHECKIN',
            'hall_id': hall.id,
            'hall_name': hall.name,
            'booking_id': active_booking.id if active_booking else None,
            'user_id': matched_user.id,
            'fullname': matched_user.fullname,
            'check_in_at': timezone.localtime(now).strftime('%H:%M:%S %d/%m/%Y'),
            'is_late': is_late,
            'late_minutes': late_minutes,
            'occupancy': hall.occupancy,
            'auto_actions': actions,
        }
        push_websocket_group(f"iot_hall_ui_{hall.id}", ws_payload)
        if active_booking:
            push_websocket_group(f"user_{active_booking.user_id}", ws_payload)
    else:
        push_websocket_group(f"iot_hall_ui_{hall.id}", {
            'type': 'OCCUPANCY_UPDATED',
            'hall_id': hall.id,
            'occupancy': hall.occupancy,
            'source': source,
            'actions': actions,
        })

    return actions


def handle_person_exited(hall, source='infrared_sequence_confirmed', occurred_at=None):
    """
    Chỉ được gọi SAU KHI Raspberry Pi xác nhận chuỗi IR_IN -> IR_OUT (`person_exited` qua MQTT):
    - KHÔNG gửi lệnh mở cửa (ESP32 tự xử lý cửa thoát nội bộ).
    - Giảm `hall.occupancy` đi 1.
    - Nếu `occupancy == 0`: cập nhật `check_out_at` cho các thành viên đang trong phòng
      và kích hoạt Backend Automation tắt Đèn PWM (0%) & Quạt PWM (0%).
    """
    ensure_hall_iot_setup(hall)
    now = occurred_at or timezone.now()

    if hall.occupancy > 0:
        hall.occupancy = max(0, hall.occupancy - 1)

    if hall.occupancy == 0:
        hall.empty_since = now
        active_bookings = Booking.objects.filter(
            hall=hall,
            status='Duyệt',
            start_at__lte=now + timedelta(minutes=30),
            end_at__gte=now - timedelta(hours=2),
        )
        for b in active_bookings:
            AttendanceLog.objects.filter(
                booking=b,
                check_in_at__isnull=False,
                check_out_at__isnull=True
            ).update(check_out_at=now, check_out_source='ROOM_EMPTY')

    hall.save(update_fields=['occupancy', 'empty_since'])

    auto_res = evaluate_hall_automation(hall)
    actions = auto_res.get('actions', [])

    push_websocket_group(f"iot_hall_ui_{hall.id}", {
        'type': 'OCCUPANCY_UPDATED',
        'hall_id': hall.id,
        'occupancy': hall.occupancy,
        'source': source,
        'actions': actions,
    })

    return hall.occupancy, actions


# Giữ alias tương thích ngược cho các điểm gọi cũ
def handle_person_exit(hall, source='DOOR_EXIT'):
    occ, _ = handle_person_exited(hall, source=source)
    return occ
