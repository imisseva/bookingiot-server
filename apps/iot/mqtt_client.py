"""
MQTT Service cho Smart Meeting Room — Giao thức v2.0 (Web Server <-> Raspberry Pi qua MQTTY TLS).

Topics:
- Server -> Pi:
    room/<slug>/command          : lệnh chỉnh quạt / đèn PWM
    room/<slug>/occupancy/ack    : xác nhận đã lưu sự kiện vào/ra vào DB
- Pi -> Server:
    room/<slug>/command/result   : kết quả thực thi lệnh (applied / failed)
    room/<slug>/devices/state    : trạng thái thực tế của quạt & đèn (từ ESP32 hoặc LLM local)
    room/<slug>/sensors          : nhiệt độ, độ ẩm, báo cháy (Web cập nhật realtime, lưu DB 1 phút/lần)
    room/<slug>/alerts           : cảnh báo cháy & lỗi nghiêm trọng
    room/<slug>/occupancy/events : sự kiện người ĐÃ VÀO / ĐÃ RA (idempotent theo event_id)
    room/<slug>/status           : online / offline của Raspberry Pi
"""

import json
import logging
import ssl
import threading
import time
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

import paho.mqtt.client as mqtt

from apps.notifications.services import push_websocket_group

logger = logging.getLogger(__name__)

# Bộ đệm throttle lưu DB cho sensors: {hall_id: last_saved_monotonic_ts}
_SENSOR_DB_LAST_SAVED = {}
_SENSOR_LOCK = threading.Lock()

# Publisher client tái sử dụng cho các request Web/Automation
_PUB_CLIENT = None
_PUB_LOCK = threading.Lock()


def _build_paho_client(client_id):
    """Khởi tạo Paho MQTT v2 client tương thích TLS (MQTTY port 8883)."""
    try:
        client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=client_id,
            protocol=mqtt.MQTTv311,
        )
    except Exception:
        client = mqtt.Client(client_id=client_id, protocol=mqtt.MQTTv311)

    username = getattr(settings, 'MQTT_USERNAME', '')
    password = getattr(settings, 'MQTT_PASSWORD', '')
    if username:
        client.username_pw_set(username, password)

    if getattr(settings, 'MQTT_USE_TLS', True):
        client.tls_set(cert_reqs=ssl.CERT_REQUIRED, tls_version=ssl.PROTOCOL_TLS_CLIENT)

    return client


def _get_publisher_client():
    global _PUB_CLIENT
    host = getattr(settings, 'MQTT_BROKER_HOST', '').strip()
    if not host:
        return None

    with _PUB_LOCK:
        if _PUB_CLIENT is not None and _PUB_CLIENT.is_connected():
            return _PUB_CLIENT

        try:
            prefix = getattr(settings, 'MQTT_CLIENT_ID_PREFIX', 'spacebook-backend')
            client_id = f"{prefix}-pub-{uuid.uuid4().hex[:8]}"
            port = int(getattr(settings, 'MQTT_BROKER_PORT', 8883))

            client = _build_paho_client(client_id)
            client.connect(host, port, keepalive=60)
            client.loop_start()
            # Đợi ngắn để socket bắt tay xong
            deadline = time.monotonic() + 2.0
            while not client.is_connected() and time.monotonic() < deadline:
                time.sleep(0.05)
            _PUB_CLIENT = client
            return _PUB_CLIENT
        except Exception as exc:
            logger.warning("Không thể kết nối MQTT Broker (%s): %s", host, exc)
            return None


def publish_mqtt(topic, payload, qos=1, retain=False):
    """
    Publish gói tin JSON lên MQTT Broker (MQTTY).
    Không làm crash request Web nếu Broker chưa cấu hình username/password hoặc đang mất mạng.
    """
    if getattr(settings, 'TESTING', False):
        return False

    # Không tự kết nối mạng thật khi đang chạy Django unit test
    import sys
    db_cfg = getattr(settings, 'DATABASES', {}).get('default', {})
    if 'test' in sys.argv or db_cfg.get('NAME') == ':memory:':
        return False

    client = _get_publisher_client()
    if not client:
        logger.debug("Bỏ qua publish MQTT tới %s (chưa có kết nối broker).", topic)
        return False

    try:
        body = json.dumps(payload, ensure_ascii=False)
        info = client.publish(topic, body, qos=qos, retain=retain)
        return info.rc == mqtt.MQTT_ERR_SUCCESS
    except Exception as exc:
        logger.warning("Lỗi publish MQTT topic=%s: %s", topic, exc)
        return False


def resolve_node_and_hall(topic=None, payload=None):
    """
    Tìm RaspberryNode và Hall từ topic MQTT (`room/01/...`) hoặc trường `room_id` (`room-01`).
    """
    from apps.halls.models import Hall
    from .models import RaspberryNode
    from .automation import ensure_hall_iot_setup

    payload = payload or {}
    room_id = (payload.get('room_id') or '').strip()

    topic_prefix = None
    room_slug = None
    if topic:
        parts = topic.strip('/').split('/')
        if len(parts) >= 2 and parts[0] == 'room':
            room_slug = parts[1]
            topic_prefix = f"room/{room_slug}"

    node = None
    if topic_prefix:
        node = RaspberryNode.objects.select_related('hall').filter(mqtt_topic_prefix=topic_prefix).first()
    if not node and room_id:
        node = RaspberryNode.objects.select_related('hall').filter(room_id=room_id).first()
    if not node and room_slug:
        candidate_rid = f"room-{room_slug}"
        node = RaspberryNode.objects.select_related('hall').filter(room_id=candidate_rid).first()
    if not node and room_slug and room_slug.isdigit() and int(room_slug) == 1:
        hall = Hall.objects.filter(id=1).first()
        if hall:
            node, _ = ensure_hall_iot_setup(hall)
    if not node and room_id:
        digits = ''.join(ch for ch in room_id if ch.isdigit())
        if digits and int(digits) == 1:
            hall = Hall.objects.filter(id=1).first()
            if hall:
                node, _ = ensure_hall_iot_setup(hall)

    if node:
        return node, node.hall
    return None, None


def _parse_person_account(person_id_val, recognition_request_id=None):
    """Phân giải `person_id` (vd: 'person_123' hoặc '123') hoặc fallback qua `recognition_request_id`."""
    from apps.accounts.models import Account
    from .models import AccessEvent

    if person_id_val is not None:
        raw = str(person_id_val).strip()
        if raw.startswith('person_'):
            raw = raw[7:]
        if raw.isdigit():
            acc = Account.objects.filter(id=int(raw)).first()
            if acc:
                return acc

    if recognition_request_id:
        ev = AccessEvent.objects.select_related('matched_user').filter(request_id=recognition_request_id).first()
        if ev and ev.matched_user:
            return ev.matched_user

    return None


def _parse_iso_dt(value):
    if not value:
        return timezone.now()
    dt = parse_datetime(str(value))
    if dt is None:
        return timezone.now()
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.utc)
    return dt


def handle_occupancy_event_payload(hall, node, data):
    """
    Xử lý MQTT topic `room/<slug>/occupancy/events`:
    - Idempotent tuyệt đối theo `event_id` UNIQUE trong cùng transaction DB.
    - Cập nhật `hall.occupancy`, ghi nhận điểm danh vào/ra, chạy Automation (backend điều khiển đèn/quạt).
    - Sau khi commit DB thành công, phát `room/<slug>/occupancy/ack`.
    """
    from .models import OccupancyEvent
    from .automation import handle_person_entered, handle_person_exited

    event_id = str(data.get('event_id') or '').strip()
    if not event_id:
        event_id = f"occ_{uuid.uuid4().hex[:12]}"

    ev_type = (data.get('type') or '').strip()
    direction = (data.get('direction') or ('in' if ev_type == 'person_entered' else 'out')).strip()
    delta = int(data.get('delta', 1 if direction == 'in' else -1))
    rec_req_id = data.get('recognition_request_id')
    source = data.get('source') or 'infrared_sequence_confirmed'
    occurred_at = _parse_iso_dt(data.get('occurred_at'))

    person = _parse_person_account(data.get('person_id'), rec_req_id) if direction == 'in' else None

    node.is_online = True
    node.last_seen = timezone.now()
    node.save(update_fields=['is_online', 'last_seen'])

    already_existed = False
    is_anomaly = False
    actions_taken = []

    with transaction.atomic():
        if OccupancyEvent.objects.filter(event_id=event_id).exists():
            already_existed = True
        else:
            # Khóa bản ghi Hall để tránh race condition khi nhiều sự kiện đến sát nhau
            hall_locked = hall.__class__.objects.select_for_update().get(pk=hall.pk)

            if ev_type == 'person_entered' or direction == 'in':
                OccupancyEvent.objects.create(
                    event_id=event_id,
                    hall=hall_locked,
                    event_type='person_entered',
                    direction='in',
                    delta=1,
                    person=person,
                    recognition_request_id=rec_req_id,
                    source=source,
                    is_anomaly=False,
                    occurred_at=occurred_at,
                )
                actions_taken = handle_person_entered(
                    hall_locked,
                    matched_user=person,
                    source=source,
                    occurred_at=occurred_at,
                )
            else:
                if hall_locked.occupancy <= 0:
                    is_anomaly = True
                    OccupancyEvent.objects.create(
                        event_id=event_id,
                        hall=hall_locked,
                        event_type='anomaly_exit_at_zero',
                        direction='out',
                        delta=0,
                        person=None,
                        recognition_request_id=None,
                        source=source,
                        is_anomaly=True,
                        occurred_at=occurred_at,
                    )
                    logger.warning(
                        "[ANOMALY] Phòng %s nhận person_exited (%s) khi occupancy đang bằng 0!",
                        hall_locked.name, event_id
                    )
                else:
                    OccupancyEvent.objects.create(
                        event_id=event_id,
                        hall=hall_locked,
                        event_type='person_exited',
                        direction='out',
                        delta=-1,
                        person=None,
                        recognition_request_id=None,
                        source=source,
                        is_anomaly=False,
                        occurred_at=occurred_at,
                    )
                    _, actions_taken = handle_person_exited(
                        hall_locked,
                        source=source,
                        occurred_at=occurred_at,
                    )

    hall.refresh_from_db()

    # Phát ACK lưu DB về cho Raspberry Pi (kể cả khi event_id đã ghi trước đó -> để Pi xóa khỏi hàng đợi retry)
    ack_topic = f"{node.topic_prefix}/occupancy/ack"
    ack_payload = {
        'event_id': event_id,
        'room_id': node.effective_room_id,
        'status': 'recorded',
        'recorded_at': timezone.now().strftime('%Y-%m-%dT%H:%M:%SZ'),
    }
    publish_mqtt(ack_topic, ack_payload, qos=1, retain=False)

    return {
        'event_id': event_id,
        'duplicate': already_existed,
        'is_anomaly': is_anomaly,
        'occupancy': hall.occupancy,
        'actions': actions_taken,
    }


def handle_sensors_payload(hall, node, data, force_db_save=False):
    """
    Xử lý MQTT topic `room/<slug>/sensors`:
    - Cập nhật giao diện Web realtime NGAY LẬP TỨC mỗi lần nhận tin nhắn (qua WebSocket).
    - Lưu vào Database (`SensorReading`) đúng 1 phút 1 lần (hoặc ngay lập tức nếu phát hiện cháy / force_db_save).
    - Kích hoạt Automation Engine phía Backend để tự điều chỉnh quạt PWM theo nhiệt độ.
    """
    from .models import IoTDevice, SensorReading
    from .automation import evaluate_hall_automation

    temp = float(data.get('temperature_c', data.get('temperature', 26.5)))
    hum_raw = data.get('humidity', data.get('humidity_pct'))
    hum = float(hum_raw) if hum_raw is not None else 60.0
    fire_detected = bool(data.get('fire_detected', False))
    now = timezone.now()

    # Cập nhật trạng thái node online
    node.is_online = True
    node.last_seen = now
    node.save(update_fields=['is_online', 'last_seen'])

    # Cập nhật riêng 2 cảm biến: Cảm biến Nhiệt độ & Độ ẩm (`dht_sensor`) và Cảm biến Báo cháy (`fire_sensor`)
    dht_state = {
        'temperature': temp,
        'humidity': hum,
        'updated_at': now.isoformat(),
    }
    fire_state = {
        'fire_detected': fire_detected,
        'updated_at': now.isoformat(),
    }
    IoTDevice.objects.filter(hall=hall, code='dht_sensor').update(
        state=dht_state,
        reported_state=dht_state,
    )
    IoTDevice.objects.filter(hall=hall, code='fire_sensor').update(
        state=fire_state,
        reported_state=fire_state,
    )

    # Throttle lưu DB: 60 giây/lần (trừ khi phát hiện cháy hoặc force_db_save)
    save_interval = int(getattr(settings, 'IOT_SENSOR_DB_SAVE_INTERVAL_SECONDS', 60))
    now_mono = time.monotonic()
    should_save_db = force_db_save or fire_detected
    with _SENSOR_LOCK:
        last_saved = _SENSOR_DB_LAST_SAVED.get(hall.id)
        if last_saved is None or (now_mono - last_saved) >= save_interval:
            should_save_db = True
        if should_save_db:
            _SENSOR_DB_LAST_SAVED[hall.id] = now_mono

    if should_save_db:
        SensorReading.objects.create(
            hall=hall,
            temperature=temp,
            humidity=hum,
            fire_detected=fire_detected,
            occupancy=hall.occupancy,
        )

    # Chạy Automation phía Backend (chỉnh quạt PWM theo nhiệt độ + số người)
    auto_res = evaluate_hall_automation(hall, current_temp=temp)

    # Đẩy realtime lên giao diện Web MỖI LẦN NHẬN TIN NHẮN MQTT
    push_websocket_group(f"iot_hall_ui_{hall.id}", {
        'type': 'TELEMETRY_UPDATE',
        'hall_id': hall.id,
        'temperature': temp,
        'humidity': hum,
        'fire_detected': fire_detected,
        'occupancy': hall.occupancy,
        'timestamp': timezone.localtime(now).strftime('%H:%M:%S'),
        'saved_to_db': should_save_db,
        'auto_actions': auto_res.get('actions', []),
    })

    if fire_detected:
        handle_alert_payload(hall, node, {
            'event_id': f"fire_sensor_{hall.id}_{int(now.timestamp())}",
            'room_id': node.effective_room_id,
            'type': 'fire_sensor_triggered',
            'severity': 'critical',
            'detected_at': now.isoformat(),
        })

    return {
        'temperature': temp,
        'humidity': hum,
        'fire_detected': fire_detected,
        'saved_to_db': should_save_db,
        'automation': auto_res,
    }


def handle_alert_payload(hall, node, data):
    """
    Xử lý MQTT topic `room/<slug>/alerts` (cảnh báo cháy / lỗi nghiêm trọng).
    Lưu DB idempotent theo `event_id` và đẩy cảnh báo khẩn cấp tới Web UI + Admin + Chủ trì.
    """
    from .models import IoTAlert
    from .views import _find_active_booking_for_hall

    event_id = str(data.get('event_id') or f"alert_{uuid.uuid4().hex[:10]}").strip()
    alert_type = str(data.get('type') or 'unknown_alert').strip()
    severity = str(data.get('severity') or 'critical').strip()
    detected_at = _parse_iso_dt(data.get('detected_at'))

    msg_map = {
        'fire_sensor_triggered': f"CẢNH BÁO CHÁY KHẨN CẤP tại {hall.name}! Cảm biến báo cháy vừa kích hoạt!",
    }
    message = data.get('message') or msg_map.get(alert_type, f"Cảnh báo [{alert_type}] tại {hall.name}")

    alert, created = IoTAlert.objects.get_or_create(
        event_id=event_id,
        defaults={
            'hall': hall,
            'alert_type': alert_type,
            'severity': severity,
            'message': message,
            'payload': data,
            'detected_at': detected_at,
        }
    )

    if created:
        if 'fire' in alert_type:
            from .models import IoTDevice
            fire_state = {'fire_detected': True, 'updated_at': detected_at.isoformat()}
            IoTDevice.objects.filter(hall=hall, code='fire_sensor').update(
                state=fire_state,
                reported_state=fire_state,
            )

        ws_payload = {
            'type': 'FIRE_ALERT' if 'fire' in alert_type else 'IOT_ALERT',
            'event_id': alert.event_id,
            'hall_id': hall.id,
            'hall_name': hall.name,
            'alert_type': alert_type,
            'severity': severity,
            'message': message,
            'timestamp': timezone.localtime(detected_at).strftime('%H:%M:%S %d/%m/%Y'),
        }
        push_websocket_group(f"iot_hall_ui_{hall.id}", ws_payload)
        push_websocket_group('admin_notifications', ws_payload)

        active_booking = _find_active_booking_for_hall(hall)
        if active_booking:
            push_websocket_group(f"user_{active_booking.user_id}", ws_payload)

    return alert


def handle_command_result_payload(hall, node, data):
    """
    Xử lý MQTT topic `room/<slug>/command/result`:
    Cập nhật trạng thái thực thi (`applied` / `failed`) và `reported_state` của thiết bị.
    """
    from .models import DeviceCommand

    now = timezone.now()
    node.is_online = True
    node.last_seen = now
    node.save(update_fields=['is_online', 'last_seen'])

    cmd_id = str(data.get('command_id') or '').strip()
    status_raw = str(data.get('status') or '').strip().lower()
    raw_val = data.get('reported_value')
    if raw_val is None:
        raw_val = data.get('value')
    if raw_val is None:
        raw_val = data.get('level')
    if raw_val is None:
        raw_val = data.get('requested_value')
    error_msg = data.get('error') or data.get('message')

    cmd = DeviceCommand.objects.select_related('device').filter(command_id=cmd_id).first()
    if not cmd and cmd_id.isdigit():
        cmd = DeviceCommand.objects.select_related('device').filter(id=int(cmd_id)).first()

    if not cmd:
        return None

    if status_raw in ('applied', 'ok', 'success', 'acked', 'done'):
        cmd.status = 'APPLIED'
        cmd.acked_at = now
        cmd.save(update_fields=['status', 'acked_at'])

        if raw_val is None and isinstance(cmd.payload, dict):
            raw_val = cmd.payload.get('value')

        dev = cmd.device
        if raw_val is not None:
            level = max(0, min(100, int(float(raw_val))))
            dev.reported_state = {'level': level, 'source': data.get('source', 'esp32'), 'updated_at': now.isoformat()}
            dev.state = {'level': level}
            dev.save(update_fields=['reported_state', 'state', 'updated_at'])

        push_websocket_group(f"iot_hall_ui_{hall.id}", {
            'type': 'DEVICE_STATE_CHANGED',
            'hall_id': hall.id,
            'device_code': dev.code,
            'device_name': dev.name,
            'state': dev.state,
            'desired_state': dev.desired_state,
            'reported_state': dev.reported_state,
            'source': data.get('source', 'esp32'),
            'command_id': cmd.command_id,
            'command_status': 'APPLIED',
        })
    else:
        cmd.status = 'FAILED'
        cmd.error_message = str(error_msg or 'ESP32/UART failed')
        cmd.save(update_fields=['status', 'error_message'])
        push_websocket_group(f"iot_hall_ui_{hall.id}", {
            'type': 'COMMAND_STATUS_CHANGED',
            'hall_id': hall.id,
            'command_id': cmd.command_id,
            'status': 'FAILED',
            'error': cmd.error_message,
        })

    return cmd


def _extract_device_level_from_payload(dev_info):
    if isinstance(dev_info, (int, float)):
        return max(0, min(100, int(dev_info)))
    if isinstance(dev_info, bool):
        return 100 if dev_info else 0
    if isinstance(dev_info, dict):
        for k in ('level', 'value', 'speed', 'brightness', 'pwm'):
            if k in dev_info and dev_info[k] is not None:
                return max(0, min(100, int(float(dev_info[k]))))
        if 'on' in dev_info:
            return 100 if dev_info['on'] else 0
    return None


def handle_devices_state_payload(hall, node, data):
    """
    Xử lý MQTT topic `room/<slug>/devices/state`:
    Đồng bộ trạng thái thực tế của quạt & đèn từ ESP32 hoặc lệnh giọng nói LLM trên Raspberry Pi.
    """
    from .models import IoTDevice, DeviceCommand

    now = timezone.now()
    node.is_online = True
    node.last_seen = now
    node.save(update_fields=['is_online', 'last_seen'])

    devices_map = data.get('devices') if isinstance(data.get('devices'), dict) else data
    source = str(data.get('source') or 'esp32').strip()
    updated = []

    for dev_code in ('fan', 'light'):
        if dev_code not in devices_map:
            continue
        level = _extract_device_level_from_payload(devices_map.get(dev_code))
        if level is None:
            continue

        dev = IoTDevice.objects.filter(hall=hall, code=dev_code).first()
        if not dev:
            continue

        dev.reported_state = {'level': level, 'source': source, 'updated_at': now.isoformat()}
        keep_pending_state = False
        if source.lower() == 'llm':
            dev.state = {'level': level}
            dev.desired_state = {'level': level, 'updated_at': now.isoformat()}
            DeviceCommand.objects.create(
                command_id=f"llm_{uuid.uuid4().hex[:10]}",
                device=dev,
                action='set_level',
                payload={'value': level},
                source='LLM',
                status='APPLIED',
                acked_at=now,
            )
        else:
            # Nếu có lệnh SENT gần đây cho thiết bị này khớp mức PWM thì tự chuyển sang APPLIED
            recent_sent = DeviceCommand.objects.filter(
                device=dev,
                status__in=('SENT', 'QUEUED'),
                created_at__gte=now - timedelta(minutes=2),
            ).order_by('-created_at').first()
            if recent_sent and (recent_sent.payload or {}).get('value') == level:
                recent_sent.status = 'APPLIED'
                recent_sent.acked_at = now
                recent_sent.save(update_fields=['status', 'acked_at'])
            elif recent_sent and (now - recent_sent.created_at).total_seconds() < 10:
                # Tránh snapshot cũ từ ESP32 ghi đè lệnh mới vừa gửi trước khi nhận command/result
                keep_pending_state = True

            if not keep_pending_state:
                dev.state = {'level': level}

        dev.save(update_fields=['reported_state', 'state', 'desired_state', 'updated_at'])
        updated.append(dev_code)

        push_websocket_group(f"iot_hall_ui_{hall.id}", {
            'type': 'DEVICE_STATE_CHANGED',
            'hall_id': hall.id,
            'device_code': dev.code,
            'device_name': dev.name,
            'state': dev.state,
            'desired_state': dev.desired_state,
            'reported_state': dev.reported_state,
            'source': source,
        })

    return updated


def handle_status_payload(hall, node, data):
    """Xử lý MQTT topic `room/<slug>/status` (hỗ trợ cả key `online` boolean lẫn `status`/`state`)."""
    if 'online' in data and data.get('online') is not None:
        raw_online = data.get('online')
        if isinstance(raw_online, bool):
            is_online = raw_online
        else:
            is_online = str(raw_online).strip().lower() in ('online', '1', 'true', 'connected', 'yes')
    else:
        status_val = str(data.get('status') or data.get('state') or 'online').strip().lower()
        is_online = status_val in ('online', '1', 'true', 'connected')
    node.is_online = is_online
    node.last_seen = timezone.now()
    node.save(update_fields=['is_online', 'last_seen'])

    push_websocket_group(f"iot_hall_ui_{hall.id}", {
        'type': 'NODE_STATUS_CHANGED',
        'hall_id': hall.id,
        'node_name': node.name,
        'is_online': is_online,
    })
    return is_online


def process_mqtt_message(topic, raw_payload):
    """
    Bộ định tuyến trung tâm cho mọi tin nhắn MQTT gửi từ Raspberry Pi về Backend.
    """
    if isinstance(raw_payload, (bytes, bytearray)):
        raw_payload = raw_payload.decode('utf-8', errors='replace')

    if isinstance(raw_payload, str):
        raw_str = raw_payload.strip()
        if raw_str.lower() in ('online', 'offline'):
            data = {'status': raw_str.lower()}
        else:
            data = json.loads(raw_str)
    elif isinstance(raw_payload, dict):
        data = raw_payload
    else:
        return None

    node, hall = resolve_node_and_hall(topic=topic, payload=data)
    if not node or not hall:
        logger.warning("Không tìm thấy phòng họp khớp với topic=%s payload=%s", topic, data)
        return None

    # Phân tách suffix sau `room/<slug>/`
    parts = topic.strip('/').split('/')
    suffix = '/'.join(parts[2:]) if len(parts) >= 3 else ''

    if suffix == 'occupancy/events':
        return handle_occupancy_event_payload(hall, node, data)
    elif suffix == 'sensors':
        return handle_sensors_payload(hall, node, data)
    elif suffix == 'alerts':
        return handle_alert_payload(hall, node, data)
    elif suffix == 'command/result':
        return handle_command_result_payload(hall, node, data)
    elif suffix == 'devices/state':
        return handle_devices_state_payload(hall, node, data)
    elif suffix == 'status':
        return handle_status_payload(hall, node, data)

    return None


# ==============================================================================
# AUTO-START BACKGROUND LISTENER TRONG TIẾN TRÌNH WEB (KHÔNG CẦN MỞ TERMINAL RIÊNG)
# ==============================================================================
_BG_LISTENER_STARTED = False
_BG_LISTENER_LOCK = threading.Lock()


def start_mqtt_background_thread():
    """
    Khởi chạy MQTT Subscriber trên 1 daemon thread bên trong Django Web Server
    (khi `MQTT_AUTO_START_IN_WEB=True`), giúp chỉ cần mở 1 terminal duy nhất khi chạy local.
    """
    global _BG_LISTENER_STARTED
    with _BG_LISTENER_LOCK:
        if _BG_LISTENER_STARTED:
            return
        _BG_LISTENER_STARTED = True

    host = getattr(settings, 'MQTT_BROKER_HOST', '').strip()
    port = int(getattr(settings, 'MQTT_BROKER_PORT', 8883))
    if not host:
        return

    def _runner():
        prefix = getattr(settings, 'MQTT_CLIENT_ID_PREFIX', 'spacebook-backend')
        client_id = f"{prefix}-web-{uuid.uuid4().hex[:8]}"
        client = _build_paho_client(client_id)

        def on_connect(c, userdata, flags, reason_code, properties=None):
            if reason_code == 0 or str(reason_code) == 'Success':
                logger.info("[MQTT-BG] Đã kết nối %s:%s -> Subscribe room/+/...", host, port)
                for topic_pattern in (
                    "room/+/occupancy/events",
                    "room/+/sensors",
                    "room/+/alerts",
                    "room/+/command/result",
                    "room/+/devices/state",
                    "room/+/status",
                ):
                    c.subscribe(topic_pattern, qos=1)
            else:
                logger.warning("[MQTT-BG] Kết nối Broker thất bại (code=%s)", reason_code)

        def on_message(c, userdata, msg):
            try:
                process_mqtt_message(msg.topic, msg.payload)
            except Exception as exc:
                logger.exception("[MQTT-BG] Lỗi xử lý topic=%s: %s", msg.topic, exc)

        client.on_connect = on_connect
        client.on_message = on_message
        client.reconnect_delay_set(min_delay=2, max_delay=30)

        while True:
            try:
                client.connect(host, port, keepalive=60)
                client.loop_forever()
            except Exception as exc:
                logger.warning("[MQTT-BG] Mất kết nối %s:%s (%s). Thử lại sau 10s...", host, port, exc)
                time.sleep(10)

    t = threading.Thread(target=_runner, name="spacebook-mqtt-listener", daemon=True)
    t.start()
