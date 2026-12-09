from datetime import timedelta
from django.db import transaction
from django.utils import timezone
from apps.notifications.models import NotificationQueue
from apps.notifications.services import push_websocket_group
from .models import Booking


BOOKING_BUFFER_MINUTES = 30


def overlapping_bookings(hall_id, start, end, exclude_id=None):
    buffer_td = timedelta(minutes=BOOKING_BUFFER_MINUTES)
    return Booking.objects.filter(
        hall_id=hall_id,
        start_at__lt=end + buffer_td,
        end_at__gt=start - buffer_td,
        status__in=['Duyệt', 'Chưa Duyệt'],
    ).exclude(pk=exclude_id).order_by('start_at', 'pk')


def slot_availability(hall_id, start, end, exclude_id=None):
    rows = list(overlapping_bookings(hall_id, start, end, exclude_id).values('status', 'start_at', 'end_at'))
    approved = [row for row in rows if row['status'] == 'Duyệt']
    state = 'booked' if approved else 'pending_overlap' if rows else 'available'
    buffer_td = timedelta(minutes=BOOKING_BUFFER_MINUTES)
    ranges = [
        (
            f"{timezone.localtime(r['start_at']):%d/%m %H:%M}–{timezone.localtime(r['end_at']):%H:%M} "
            f"(trống lại từ {timezone.localtime(r['end_at'] + buffer_td):%H:%M}, +30p)"
        )
        for r in approved or rows
    ]
    message = {
        'available': 'Khung giờ còn trống',
        'pending_overlap': 'Có yêu cầu khác đang chờ (tính cả 30p sau khi kết thúc). Bạn vẫn có thể đăng ký.',
        'booked': 'Phòng đã được đặt (cần cách giờ kết thúc cuộc họp trước 30 phút)',
    }[state]
    return {'state': state, 'ranges': ranges, 'message': ' · '.join([message, *ranges])}


def notify_displaced_bookings(booking):
    waiting = overlapping_bookings(booking.hall_id, booking.start_at, booking.end_at, booking.pk)
    displaced = list(waiting.exclude(status='Duyệt').select_related('user'))
    for candidate in displaced:
        url = f'/bookings/{candidate.pk}/reschedule/'
        message = f'{booking.hall.name} đã được đặt trong khung giờ bạn chọn cho “{candidate.title}”.'
        NotificationQueue.objects.create(
            recipient_id=candidate.user_id, subject='Đổi giờ hoặc phòng', message=message,
            notification_type='CONFLICT_ALERT', action_url=url, status='SENT', sent_at=timezone.now(),
        )
        payload = {'type': 'CONFLICT_ALERT', 'message': message, 'action_url': url, 'booking_id': candidate.pk}
        transaction.on_commit(lambda group=f'user_{candidate.user_id}', data=payload:
                              push_websocket_group(group, data), robust=True)
    return displaced


def process_booking_deadlines(now=None, urgent_minutes=30):
    """
    1. Đơn 'Chưa Duyệt' đã qua giờ họp (end_at <= now) -> tự động đổi thành 'Từ Chối'.
    2. Đơn 'Chưa Duyệt' sát giờ họp (còn <= urgent_minutes phút) -> gửi thông báo + email cho Admin (1 lần/đơn).
    """
    now = now or timezone.now()
    urgent_horizon = now + timedelta(minutes=urgent_minutes)

    if not Booking.objects.filter(status='Chưa Duyệt', start_at__lte=urgent_horizon).exists():
        return {'expired_count': 0, 'urgent_count': 0}

    from apps.accounts.models import Account
    from apps.notifications.services import enqueue_notification, notify_booking_status_updated

    expired = list(
        Booking.objects.filter(status='Chưa Duyệt', end_at__lte=now).select_related('user', 'hall')
    )
    if expired:
        hall_ids = {b.hall_id for b in expired}
        with transaction.atomic():
            Booking.objects.filter(pk__in=[b.pk for b in expired], status='Chưa Duyệt').update(
                status='Từ Chối', conflict=False
            )
            recalculate_all_conflicts(hall_ids)
        for b in expired:
            b.status = 'Từ Chối'
            b.conflict = False
            try:
                notify_booking_status_updated(b, 'Chưa Duyệt', 'Từ Chối')
            except Exception:
                pass

    upcoming = list(
        Booking.objects.filter(
            status='Chưa Duyệt',
            start_at__gt=now,
            start_at__lte=urgent_horizon,
        ).select_related('user', 'hall')
    )
    urgent_count = 0
    if upcoming:
        admins = list(Account.objects.filter(role='Admin', is_active=True))
        for b in upcoming:
            urgent_url = f'/admin/bookings/?urgent={b.id}'
            if NotificationQueue.objects.filter(action_url=urgent_url).exists():
                continue
            time_range = f"{timezone.localtime(b.start_at):%H:%M %d/%m} - {timezone.localtime(b.end_at):%H:%M %d/%m}"
            subject = f"[Sắp đến giờ] Đơn #{b.id} chưa được duyệt: {b.title}"
            msg = (
                f"Đơn đặt phòng #{b.id} ({b.title}) tại {b.hall.name} ({time_range}) "
                f"sắp bắt đầu nhưng vẫn đang ở trạng thái Chưa Duyệt. Vui lòng kiểm tra và phê duyệt sớm."
            )
            ws_payload = {
                'type': 'CONFLICT_ALERT',
                'booking_id': b.id,
                'title': b.title,
                'hall': b.hall.name,
                'action_url': urgent_url,
                'message': msg,
            }
            if not admins:
                enqueue_notification(
                    recipient_user=None,
                    recipient_email='',
                    subject=subject,
                    message=msg,
                    notification_type='CONFLICT_ALERT',
                    action_url=urgent_url,
                    websocket_target_group='admin_notifications',
                    websocket_payload=ws_payload,
                )
            else:
                for idx, admin_user in enumerate(admins):
                    enqueue_notification(
                        recipient_user=admin_user,
                        recipient_email=admin_user.email or '',
                        subject=subject,
                        message=msg,
                        notification_type='CONFLICT_ALERT',
                        action_url=urgent_url,
                        websocket_target_group='admin_notifications' if idx == 0 else None,
                        websocket_payload=ws_payload if idx == 0 else None,
                    )
            urgent_count += 1

    return {'expired_count': len(expired), 'urgent_count': urgent_count}


@transaction.atomic
def recalculate_all_conflicts(hall_ids=None):
    """
    Quét và tính toán lại cờ Conflict cho tất cả các cuộc họp (Booking).
    Được gọi tự động khi tạo mới hoặc khi Admin thay đổi trạng thái phê duyệt.
    """
    all_bookings = Booking.objects.all()
    if hall_ids is not None:
        all_bookings = all_bookings.filter(hall_id__in=hall_ids)

    for booking in all_bookings:
        if booking.status in ['Từ Chối', 'Đã Hủy']:
            if booking.conflict:
                booking.conflict = False
                booking.save(update_fields=['conflict'])
            continue

        buffer_td = timedelta(minutes=BOOKING_BUFFER_MINUTES)
        has_conflict = Booking.objects.filter(
            hall_id=booking.hall_id,
            start_at__lt=booking.end_at + buffer_td,
            end_at__gt=booking.start_at - buffer_td,
        ).exclude(id=booking.id).exclude(status__in=['Từ Chối', 'Đã Hủy']).exists()

        if booking.conflict != has_conflict:
            booking.conflict = has_conflict
            booking.save(update_fields=['conflict'])
