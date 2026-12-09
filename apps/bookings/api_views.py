from datetime import timedelta
from django.conf import settings
from django.http import JsonResponse
from django.utils import timezone
from apps.halls.models import Hall
from apps.bookings.models import Booking, MeetingParticipant
from apps.notifications.models import NotificationQueue
from django.conf import settings

def mobile_data_view(request):
    """
    API JSON tổng hợp dữ liệu thời gian thực cho ứng dụng Flutter Mobile SpaceBook.
    Yêu cầu xác thực phiên đăng nhập (Session cookie).
    Trả về:
      - user: Thông tin người dùng hiện tại, trạng thái Face ID
      - halls: Danh sách phòng họp, quyền điều khiển IoT, trạng thái kết nối
      - my_bookings: Lịch đặt phòng của chính người dùng
      - active_meeting: Cuộc họp đang diễn ra trong khung điều khiển IoT (nếu có)
      - invitations: Lời mời tham dự cuộc họp được gửi tới người dùng
      - calendar_bookings: Toàn bộ lịch họp cơ quan đã được duyệt
    """
    if not request.user.is_authenticated:
        return JsonResponse({
            'unauthenticated': True,
            'error': 'Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.'
        }, status=401)

    now = timezone.now()
    user = request.user
    is_admin = getattr(user, 'role', '') == 'Admin'

    # 1. USER PROFILE
    face_enrolled = bool(getattr(user, 'face_enrolled', False))
    avatar_url = None
    if hasattr(user, 'face_profile') and user.face_profile and user.face_profile.photo_url:
        avatar_url = user.face_profile.photo_url
    elif hasattr(user, 'avatar_url') and user.avatar_url:
        avatar_url = user.avatar_url

    unread_notifs = NotificationQueue.objects.filter(recipient=user, is_read=False).count()
    user_data = {
        'id': user.id,
        'username': user.username,
        'fullname': getattr(user, 'fullname', '') or user.username,
        'email': getattr(user, 'email', '') or '',
        'role': getattr(user, 'role', 'User'),
        'avatar_url': avatar_url,
        'face_enrolled': face_enrolled,
        'face_pending': hasattr(user, 'face_submission'),
        'unread_notifications_count': unread_notifs,
    }

    # 2. ACTIVE CONTROL & ACTIVE MEETING
    # Khung điều khiển: bắt đầu trước 15 phút và chưa kết thúc
    control_window_start = now + timedelta(minutes=15)

    # Cuộc họp mà người dùng làm chủ trì (Host) đã được duyệt và đang trong khung giờ
    active_host_bookings = list(
        Booking.objects.filter(
            user=user,
            status='Duyệt',
            start_at__lte=control_window_start,
            end_at__gte=now,
        )
        .select_related('hall')
        .order_by('start_at')
    )
    user_controllable_hall_ids = {b.hall_id for b in active_host_bookings}

    # Tìm cuộc họp đang kích hoạt cho màn hình điều khiển console
    active_meeting_obj = active_host_bookings[0] if active_host_bookings else None
    if not active_meeting_obj:
        # Nếu không phải chủ trì, kiểm tra xem có phải khách mời đã đồng ý của cuộc họp đang diễn ra không
        accepted_part = (
            MeetingParticipant.objects.filter(
                user=user,
                invite_status='ACCEPTED',
                booking__status='Duyệt',
                booking__start_at__lte=control_window_start,
                booking__end_at__gte=now,
            )
            .select_related('booking', 'booking__hall')
            .order_by('booking__start_at')
            .first()
        )
        if accepted_part:
            active_meeting_obj = accepted_part.booking

    active_meeting_data = None
    if active_meeting_obj:
        is_host_or_admin = is_admin or (active_meeting_obj.user_id == user.id)
        can_control = is_host_or_admin and (active_meeting_obj.hall_id in user_controllable_hall_ids or is_admin)

        participants_data = []
        for p in active_meeting_obj.participants.select_related('user').all():
            p_status_str = (
                'Đã đồng ý' if p.invite_status == 'ACCEPTED'
                else ('Đã từ chối' if p.invite_status == 'DECLINED' else 'Chờ phản hồi')
            )
            participants_data.append({
                'name': getattr(p.user, 'fullname', '') or p.user.username,
                'role': 'Chủ trì' if p.role == 'HOST' else 'Khách mời',
                'status': p_status_str,
            })

        is_currently_running = active_meeting_obj.start_at <= now <= active_meeting_obj.end_at
        node_online = bool(getattr(getattr(active_meeting_obj.hall, 'node', None), 'is_online', False))
        latest_reading = active_meeting_obj.hall.sensor_readings.order_by('-created_at').first() if node_online else None
        sensor_data = {
            'temperature': latest_reading.temperature if latest_reading else None,
            'humidity': latest_reading.humidity if latest_reading else None,
            'fire_detected': latest_reading.fire_detected if latest_reading else False,
            'occupancy': latest_reading.occupancy if latest_reading else None,
        }

        if node_online:
            light_dev = active_meeting_obj.hall.iot_devices.filter(code='light').first()
            fan_dev = active_meeting_obj.hall.iot_devices.filter(code='fan').first()
            light_level = (light_dev.state or {}).get('level') if (light_dev and light_dev.state) else None
            fan_level = (fan_dev.state or {}).get('level') if (fan_dev and fan_dev.state) else None
        else:
            light_level = None
            fan_level = None

        active_meeting_data = {
            'id': active_meeting_obj.id,
            'title': active_meeting_obj.title,
            'hall_name': active_meeting_obj.hall.name,
            'hall_id': active_meeting_obj.hall.id,
            'start_at': timezone.localtime(active_meeting_obj.start_at).strftime('%H:%M %d/%m'),
            'end_at': timezone.localtime(active_meeting_obj.end_at).strftime('%H:%M %d/%m'),
            'status': 'Đang diễn ra' if is_currently_running else 'Sắp diễn ra',
            'is_host': is_host_or_admin,
            'can_control': can_control,
            'node_online': node_online,
            'light_level': int(light_level) if light_level is not None else None,
            'fan_level': int(fan_level) if fan_level is not None else None,
            'participants': participants_data,
            'sensors': sensor_data,
        }

    # 3. HALLS LIST
    halls = list(Hall.objects.select_related('node').all().order_by('name'))
    halls_data = []
    for h in halls:
        can_control = is_admin or (h.id in user_controllable_hall_ids)
        node_id = None
        node_online = False
        if hasattr(h, 'node') and h.node:
            node_id = h.node.device_id or h.node.room_id
            node_online = bool(h.node.is_online)

        halls_data.append({
            'id': h.id,
            'name': h.name,
            'capacity': h.capacity,
            'location': h.location or 'Tòa nhà chính',
            'status': h.status,
            'image_url': h.get_image_url,
            'node_id': node_id,
            'node_online': node_online,
            'user_can_control_now': can_control,
        })

    # 4. MY BOOKINGS (Lịch đặt phòng của tài khoản)
    my_bookings_qs = list(
        Booking.objects.filter(user=user)
        .select_related('hall')
        .prefetch_related('participants')
        .order_by('-start_at')
    )
    pending_list = [b for b in my_bookings_qs if b.status == 'Chưa Duyệt']
    approved_ranges = []
    if pending_list:
        buffer_td = timedelta(minutes=30)
        approved_ranges = list(
            Booking.objects.filter(
                hall_id__in={b.hall_id for b in pending_list},
                status='Duyệt',
                start_at__lt=max(b.end_at for b in pending_list) + buffer_td,
                end_at__gt=min(b.start_at for b in pending_list) - buffer_td,
            ).values('hall_id', 'start_at', 'end_at')
        )
    my_bookings_data = []
    for b in my_bookings_qs:
        buffer_td = timedelta(minutes=30)
        has_approved_conflict = (
            b.status == 'Chưa Duyệt'
            and any(
                a['hall_id'] == b.hall_id
                and a['start_at'] < b.end_at + buffer_td
                and a['end_at'] > b.start_at - buffer_td
                for a in approved_ranges
            )
        )
        my_bookings_data.append({
            'id': b.id,
            'hall_id': b.hall_id,
            'title': b.title,
            'hall_name': b.hall.name,
            'hall_location': b.hall.location or 'Tòa nhà chính',
            'start_at': timezone.localtime(b.start_at).strftime('%H:%M %d/%m'),
            'end_at': timezone.localtime(b.end_at).strftime('%H:%M %d/%m'),
            'can_cancel': b.status in ('Chưa Duyệt', 'Duyệt') and b.end_at > now,
            'status': b.status,
            'conflict': has_approved_conflict,
            'participants_count': b.participants.count(),
            'attendee': b.attendee,
            'content': b.content or '',
            'requirement': b.requirement or '',
            'late_grace_minutes': b.late_grace_minutes,
        })

    # 5. INVITATIONS (Thư mời họp được gửi tới tài khoản này)
    invitations_qs = (
        MeetingParticipant.objects.filter(user=user)
        .exclude(role='HOST')
        .select_related('booking', 'booking__hall', 'booking__user')
        .order_by('-invited_at')
    )
    invitations_data = []
    for p in invitations_qs:
        invitations_data.append({
            'id': p.id,
            'token': p.invite_token,
            'title': p.booking.title,
            'hall_name': p.booking.hall.name if p.booking.hall else 'Phòng họp cơ quan',
            'host': getattr(p.booking.user, 'fullname', '') or p.booking.user.username,
            'start_at': timezone.localtime(p.booking.start_at).strftime('%H:%M %d/%m'),
            'status': p.invite_status,
        })

    # 6. CALENDAR BOOKINGS (Toàn bộ lịch họp cơ quan đã duyệt)
    calendar_qs = (
        Booking.objects.filter(status='Duyệt')
        .select_related('hall', 'user')
        .order_by('start_at')
    )
    calendar_data = []
    for b in calendar_qs:
        calendar_data.append({
            'start_date': timezone.localdate(b.start_at).isoformat(),
            'last_date': timezone.localdate(b.end_at - timedelta(microseconds=1)).isoformat(),
            'id': b.id,
            'title': b.title,
            'hall_name': b.hall.name,
            'host': getattr(b.user, 'fullname', '') or b.user.username,
            'start_at': timezone.localtime(b.start_at).strftime('%H:%M %d/%m'),
            'end_at': timezone.localtime(b.end_at).strftime('%H:%M %d/%m'),
        })

    split_services = getattr(settings, 'SPLIT_SERVICES', False)
    api_ws_port = getattr(settings, 'API_WS_PORT', '8001')
    ws_port = int(api_ws_port) if split_services else None

    return JsonResponse({
        'user': user_data,
        'halls': halls_data,
        'my_bookings': my_bookings_data,
        'active_meeting': active_meeting_data,
        'invitations': invitations_data,
        'calendar_bookings': calendar_data,
        'ws_port': ws_port,
    })
