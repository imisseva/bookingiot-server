"""Read-only tools for a room node; authorization happens before the graph."""
from datetime import timedelta

from django.utils import timezone

from apps.bookings.models import AttendanceLog, Booking, MeetingParticipant
from apps.iot.models import RaspberryNode
from apps.iot.models import IoTDevice
from apps.iot.automation import send_device_command
from .iot_tools import is_iot_execution_enabled, _device_level


def _hall(node_id: int):
    return RaspberryNode.objects.select_related('hall').get(pk=node_id).hall


def device_hall_info(node_id: int) -> dict:
    hall = _hall(node_id)
    return {'ok': True, 'hall': {
        'id': hall.pk, 'name': hall.name, 'capacity': hall.capacity,
        'location': hall.location, 'status': hall.status,
    }, 'equipments': []}


def device_iot_status(node_id: int) -> dict:
    hall = _hall(node_id)
    reading = hall.sensor_readings.order_by('-created_at').first()
    return {'ok': True, 'hall_id': hall.pk, 'hall_name': hall.name,
            'occupancy': hall.occupancy, 'temperature': reading.temperature if reading else None,
            'humidity': reading.humidity if reading else None,
            'fire_detected': reading.fire_detected if reading else None}


def device_set_level(node_id: int, device_code: str, level: int | None) -> dict:
    """Send a light/fan command only to the room bound to the node token."""
    if device_code not in {'light', 'fan'}:
        return {'ok': False, 'code': 'invalid_device', 'message': 'Thiết bị không hợp lệ.'}
    if type(level) is not int or not 0 <= level <= 100:
        return {'ok': False, 'code': 'invalid_level',
                'message': 'Vui lòng nói rõ mức đèn hoặc quạt từ 0 đến 100 phần trăm.'}
    hall = _hall(node_id)
    device = IoTDevice.objects.filter(hall=hall, code=device_code).first()
    if device is None:
        return {'ok': False, 'code': 'device_not_found',
                'message': f'Không tìm thấy {device_code} tại {hall.name}.'}
    label = 'đèn' if device_code == 'light' else 'quạt'
    if _device_level(device) == level:
        return {'ok': True, 'code': 'already_at_target', 'hall_id': hall.pk,
                'device': device_code, 'level': level,
                'message': f'{label.capitalize()} tại {hall.name} đã ở mức {level}%.'}
    if not is_iot_execution_enabled():
        return {'ok': True, 'code': 'dry_run', 'simulated': True,
                'hall_id': hall.pk, 'device': device_code, 'level': level,
                'message': f'[Chế độ mô phỏng] Chưa gửi lệnh đặt {label} tại {hall.name} thành {level}%.'}
    command = send_device_command(device, 'set_level', {'value': level},
                                  source='LLM', issued_by=None)
    return {'ok': True, 'code': 'executed', 'simulated': False,
            'command_id': command.command_id, 'hall_id': hall.pk,
            'device': device_code, 'level': level,
            'message': f'Đã gửi lệnh đặt {label} tại {hall.name} thành {level}%.'}


def device_meeting_info(node_id: int) -> dict:
    hall = _hall(node_id)
    now = timezone.now()
    booking = Booking.objects.filter(
        hall=hall, status='Duyệt', end_at__gte=now,
        start_at__lte=now + timedelta(minutes=15),
    ).order_by('start_at').first()
    if booking is None:
        return {'ok': True, 'found': False,
                'message': f'Hiện không có cuộc họp đang diễn ra hoặc sắp bắt đầu tại {hall.name}.'}

    participants = [p.user.fullname or p.user.username for p in
                    MeetingParticipant.objects.filter(booking=booking).select_related('user')]
    late = [{'name': item.user.fullname or item.user.username,
             'late_minutes': item.late_minutes} for item in
            AttendanceLog.objects.filter(booking=booking, is_late=True).select_related('user')]
    return {'ok': True, 'found': True, 'meeting_id': booking.pk,
            'title': booking.title, 'hall_name': hall.name,
            'start_at': timezone.localtime(booking.start_at).strftime('%H:%M %d/%m/%Y'),
            'is_running': booking.start_at <= now <= booking.end_at,
            'participants': [{'name': name} for name in participants],
            'late_members': late}


def device_schedule(node_id: int) -> dict:
    hall = _hall(node_id)
    today = timezone.localdate()
    slots = Booking.objects.filter(
        hall=hall, status='Duyệt', start_at__date=today,
    ).order_by('start_at')
    return {'ok': True, 'hall_id': hall.pk, 'hall_name': hall.name,
            'date': today.strftime('%d/%m/%Y'),
            'booked_slots': [{'title': item.title,
                              'start_at': timezone.localtime(item.start_at).strftime('%H:%M'),
                              'end_at': timezone.localtime(item.end_at).strftime('%H:%M')}
                             for item in slots]}
