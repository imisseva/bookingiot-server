from django.db import transaction
from django.utils import timezone
from apps.notifications.models import NotificationQueue
from apps.notifications.services import push_websocket_group
from .models import Booking


def overlapping_bookings(hall_id, start, end, exclude_id=None):
    return Booking.objects.filter(
        hall_id=hall_id, start_at__lt=end, end_at__gt=start,
        status__in=['Duyệt', 'Chưa Duyệt', 'Dự bị'],
    ).exclude(pk=exclude_id).order_by('start_at', 'pk')


def slot_availability(hall_id, start, end, exclude_id=None):
    rows = list(overlapping_bookings(hall_id, start, end, exclude_id).values('status', 'start_at', 'end_at'))
    approved = [row for row in rows if row['status'] == 'Duyệt']
    state = 'booked' if approved else 'pending_overlap' if rows else 'available'
    ranges = [
        f"{timezone.localtime(r['start_at']):%d/%m %H:%M}–{timezone.localtime(r['end_at']):%d/%m %H:%M}"
        for r in approved or rows
    ]
    message = {
        'available': 'Khung giờ còn trống',
        'pending_overlap': 'Có yêu cầu khác đang chờ. Bạn vẫn có thể đăng ký.',
        'booked': 'Phòng đã được đặt',
    }[state]
    return {'state': state, 'ranges': ranges, 'message': ' · '.join([message, *ranges])}


def notify_displaced_bookings(booking):
    waiting = overlapping_bookings(booking.hall_id, booking.start_at, booking.end_at, booking.pk)
    for candidate in waiting.exclude(status='Duyệt'):
        url = f'/bookings/{candidate.pk}/reschedule/'
        message = f'{booking.hall.name} đã được đặt trong khung giờ bạn chọn cho “{candidate.title}”.'
        NotificationQueue.objects.create(
            recipient_id=candidate.user_id, subject='Đổi giờ hoặc phòng', message=message,
            notification_type='CONFLICT_ALERT', action_url=url, status='SENT', sent_at=timezone.now(),
        )
        payload = {'type': 'CONFLICT_ALERT', 'message': message, 'action_url': url, 'booking_id': candidate.pk}
        transaction.on_commit(lambda group=f'user_{candidate.user_id}', data=payload:
                              push_websocket_group(group, data), robust=True)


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

        has_conflict = Booking.objects.filter(
            hall_id=booking.hall_id,
            start_at__lt=booking.end_at,
            end_at__gt=booking.start_at,
        ).exclude(id=booking.id).exclude(status__in=['Từ Chối', 'Đã Hủy']).exists()

        if booking.conflict != has_conflict:
            booking.conflict = has_conflict
            booking.save(update_fields=['conflict'])
