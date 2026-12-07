"""IoT device inspection and safe command execution tools."""
import logging
import os
from apps.accounts.models import Account
from apps.iot.automation import ensure_hall_iot_setup_if_needed, send_device_command
from apps.iot.models import IoTDevice
from apps.iot.views import _get_user_hall_control_context
from .hall_tools import resolve_hall

log = logging.getLogger(__name__)


def is_iot_execution_enabled() -> bool:
    """Enable real IoT commands by default; allow explicit opt-out for simulation."""
    return os.getenv('AI_AGENT_IOT_ENABLED', 'true').strip().lower() in ('1', 'true', 'yes', 'on')


def _device_level(device: IoTDevice | None) -> int | None:
    if not device:
        return None
    for src in (device.state, device.reported_state, device.desired_state):
        if isinstance(src, dict) and 'level' in src and src['level'] is not None:
            try:
                return int(src['level'])
            except (TypeError, ValueError):
                pass
    return None


def get_hall_iot_status(user_id: int, hall_id: int | None = None, hall_name: str | None = None) -> dict:
    """Query current IoT device states and latest sensor telemetry for a hall."""
    user = Account.objects.filter(pk=user_id, is_active=True).first()
    if not user:
        return {'ok': False, 'code': 'user_not_found', 'message': 'Không tìm thấy tài khoản người dùng.'}

    hall = resolve_hall(hall_id=hall_id, hall_name=hall_name)
    if not hall:
        return {'ok': False, 'code': 'hall_not_found', 'message': 'Vui lòng chọn hoặc nêu rõ phòng họp cần kiểm tra.'}

    ensure_hall_iot_setup_if_needed(hall)
    ctx = _get_user_hall_control_context(user, hall)

    devices = {d.code: d for d in hall.iot_devices.all()}
    light_dev = devices.get('light')
    fan_dev = devices.get('fan')
    dht_dev = devices.get('dht_sensor')
    fire_dev = devices.get('fire_sensor')
    latest_reading = hall.sensor_readings.order_by('-created_at').first()

    temp = None
    humidity = None
    if latest_reading:
        temp = latest_reading.temperature
        humidity = latest_reading.humidity
    elif dht_dev and isinstance(dht_dev.state, dict):
        temp = dht_dev.state.get('temperature')
        humidity = dht_dev.state.get('humidity')

    fire_detected = bool(
        latest_reading.fire_detected
        if latest_reading
        else (fire_dev.state or {}).get('fire_detected', False) if fire_dev else False
    )

    return {
        'ok': True,
        'hall_id': hall.id,
        'hall_name': hall.name,
        'can_control': ctx['can_control'],
        'auto_mode': hall.auto_mode,
        'occupancy': hall.occupancy,
        'node_online': bool(getattr(getattr(hall, 'node', None), 'is_online', False)),
        'light_level': _device_level(light_dev),
        'fan_level': _device_level(fan_dev),
        'temperature': temp,
        'humidity': humidity,
        'fire_detected': fire_detected,
        'iot_execution_enabled': is_iot_execution_enabled(),
    }


def issue_level_command(
    user_id: int,
    hall_id: int | None,
    device_code: str,
    level: int | None,
    confirmed: bool = False,
    hall_name: str | None = None,
) -> dict:
    """Validate permission, bounds, duplicate state, and dry-run mode before sending PWM command."""
    if device_code not in ('light', 'fan'):
        return {'ok': False, 'code': 'invalid_device', 'message': 'Thiết bị không hợp lệ (chỉ hỗ trợ đèn hoặc quạt).'}

    if level is None or type(level) is not int or not (0 <= level <= 100):
        return {
            'ok': False,
            'code': 'invalid_level',
            'message': 'Mức điều chỉnh phải là số nguyên từ 0 đến 100%.',
        }

    user = Account.objects.filter(pk=user_id, is_active=True).first()
    if not user:
        return {'ok': False, 'code': 'user_not_found', 'message': 'Không tìm thấy tài khoản người dùng.'}

    hall = resolve_hall(hall_id=hall_id, hall_name=hall_name)
    if not hall:
        return {
            'ok': False,
            'code': 'hall_required',
            'message': 'Chưa xác định được phòng họp. Vui lòng chọn phòng hoặc nói rõ tên phòng.',
        }

    ctx = _get_user_hall_control_context(user, hall)
    if not ctx['can_control']:
        return {
            'ok': False,
            'code': 'permission_denied',
            'message': (
                f'Bạn không có quyền điều khiển thiết bị tại {hall.name}. '
                'Chỉ Admin hoặc người chủ trì trong khung giờ cuộc họp (sớm tối đa 30 phút) mới được phép.'
            ),
        }

    ensure_hall_iot_setup_if_needed(hall)
    device = IoTDevice.objects.filter(hall=hall, code=device_code).first()
    if not device:
        return {'ok': False, 'code': 'device_not_found', 'message': f'Không tìm thấy thiết bị {device_code} tại {hall.name}.'}

    device_label = 'đèn' if device_code == 'light' else 'quạt'
    current_level = _device_level(device)
    if current_level is not None and current_level == level:
        return {
            'ok': True,
            'code': 'already_at_target',
            'simulated': not is_iot_execution_enabled(),
            'hall_id': hall.id,
            'hall_name': hall.name,
            'device': device_code,
            'level': level,
            'message': f'{device_label.capitalize()} tại {hall.name} hiện đã ở mức {level}%, không cần gửi lại lệnh.',
        }

    if not is_iot_execution_enabled():
        return {
            'ok': True,
            'code': 'dry_run',
            'simulated': True,
            'hall_id': hall.id,
            'hall_name': hall.name,
            'device': device_code,
            'level': level,
            'confirmed': confirmed,
            'message': (
                f'[Chế độ mô phỏng] Đã kiểm tra quyền và xác nhận lệnh đặt {device_label} '
                f'tại {hall.name} thành {level}%, nhưng chưa gửi lệnh thật vì AI_AGENT_IOT_ENABLED=false.'
            ),
        }

    cmd = send_device_command(device, 'set_level', {'value': level}, source='LLM', issued_by=user)
    log.info('AI Agent sent IoT command_id=%s hall_id=%s device=%s level=%s user_id=%s',
             cmd.command_id, hall.id, device_code, level, user.id)
    return {
        'ok': True,
        'code': 'executed',
        'simulated': False,
        'command_id': cmd.command_id,
        'hall_id': hall.id,
        'hall_name': hall.name,
        'device': device_code,
        'level': level,
        'message': f'Đã gửi lệnh điều chỉnh {device_label} tại {hall.name} thành {level}%.',
    }


def issue_door_unlock_command(
    user_id: int,
    hall_id: int | None,
    confirmed: bool = False,
    hall_name: str | None = None,
) -> dict:
    """Sensitive action: always requires explicit confirmation and respects AI_AGENT_IOT_ENABLED."""
    user = Account.objects.filter(pk=user_id, is_active=True).first()
    if not user:
        return {'ok': False, 'code': 'user_not_found', 'message': 'Không tìm thấy tài khoản người dùng.'}

    hall = resolve_hall(hall_id=hall_id, hall_name=hall_name)
    if not hall:
        return {'ok': False, 'code': 'hall_required', 'message': 'Vui lòng chọn hoặc nêu rõ phòng họp cần mở cửa.'}

    ctx = _get_user_hall_control_context(user, hall)
    if not ctx['can_control']:
        return {
            'ok': False,
            'code': 'permission_denied',
            'message': f'Bạn không có quyền mở cửa phòng {hall.name}.',
        }

    if not confirmed:
        return {
            'ok': False,
            'code': 'confirmation_required',
            'requires_confirmation': True,
            'hall_id': hall.id,
            'hall_name': hall.name,
            'message': f'Mở cửa phòng {hall.name} là thao tác nhạy cảm. Vui lòng xác nhận trước khi thực hiện.',
        }

    door_dev = (
        hall.iot_devices.filter(code='door').first()
        or hall.iot_devices.filter(device_type='RELAY_LOCK').first()
    )
    if not door_dev:
        return {
            'ok': False,
            'code': 'device_not_found',
            'message': f'Phòng {hall.name} hiện chưa được gắn thiết bị chốt cửa điện tử.',
        }

    if not is_iot_execution_enabled():
        return {
            'ok': True,
            'code': 'dry_run',
            'simulated': True,
            'hall_id': hall.id,
            'hall_name': hall.name,
            'message': f'[Chế độ mô phỏng] Đã xác nhận yêu cầu mở cửa {hall.name}, nhưng chưa gửi lệnh thật vì AI_AGENT_IOT_ENABLED=false.',
        }

    cmd = send_device_command(door_dev, 'unlock', {'duration': 5}, source='LLM', issued_by=user)
    return {
        'ok': True,
        'code': 'executed',
        'simulated': False,
        'command_id': cmd.command_id,
        'hall_id': hall.id,
        'hall_name': hall.name,
        'message': f'Đã gửi lệnh mở chốt cửa phòng {hall.name} trong 5 giây.',
    }
