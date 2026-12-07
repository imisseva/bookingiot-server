"""Booking query and management tools using existing SpaceBook business logic."""
from datetime import datetime, time as dt_time, timedelta
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from apps.accounts.models import Account
from apps.bookings.models import Booking, MeetingParticipant
from apps.bookings.services import slot_availability, recalculate_all_conflicts
from apps.halls.models import Hall
from .hall_tools import resolve_hall


def get_my_bookings(user_id: int, upcoming_only: bool = True, limit: int = 5,
                    hall_id: int | None = None) -> dict:
    """Return bookings hosted by or participated in by the authenticated user."""
    user = Account.objects.filter(pk=user_id, is_active=True).first()
    if not user:
        return {'ok': False, 'code': 'user_not_found', 'bookings': []}

    now = timezone.now()
    qs = Booking.objects.filter(
        Q(user=user) | Q(participants__user=user, participants__invite_status='ACCEPTED')
    ).select_related('hall', 'user').distinct()
    if hall_id is not None:
        qs = qs.filter(hall_id=hall_id)

    if upcoming_only:
        qs = qs.filter(end_at__gte=now).exclude(status__in=['Từ Chối', 'Đã Hủy']).order_by('start_at')
    else:
        qs = qs.order_by('-start_at')

    bookings = []
    for b in qs[:max(1, min(limit, 10))]:
        bookings.append({
            'id': b.id,
            'title': b.title,
            'hall_id': b.hall_id,
            'hall_name': b.hall.name,
            'status': b.status,
            'is_host': b.user_id == user.id,
            'start_at': timezone.localtime(b.start_at).strftime('%H:%M %d/%m/%Y'),
            'end_at': timezone.localtime(b.end_at).strftime('%H:%M %d/%m/%Y'),
            'conflict': bool(b.conflict),
        })

    return {'ok': True, 'count': len(bookings), 'bookings': bookings}


def check_hall_availability(
    user_id: int,
    hall_id: int | None = None,
    hall_name: str | None = None,
    date_str: str | None = None,
) -> dict:
    """Check approved/pending bookings for a hall on a target date (defaults to today)."""
    user = Account.objects.filter(pk=user_id, is_active=True).first()
    if not user:
        return {'ok': False, 'code': 'user_not_found'}

    hall = resolve_hall(hall_id=hall_id, hall_name=hall_name)
    if not hall:
        return {'ok': False, 'code': 'hall_not_found', 'message': 'Vui lòng chọn hoặc nêu rõ phòng họp cần tra cứu lịch.'}

    tz = timezone.get_current_timezone()
    target_date = timezone.localdate()
    if date_str:
        try:
            target_date = datetime.strptime(date_str.strip(), '%Y-%m-%d').date()
        except ValueError:
            return {'ok': False, 'code': 'invalid_date', 'message': 'Định dạng ngày không hợp lệ (YYYY-MM-DD).'}

    day_start = timezone.make_aware(datetime.combine(target_date, dt_time.min), tz)
    day_end = day_start + timedelta(days=1)

    bookings_qs = (
        Booking.objects.filter(
            hall=hall,
            start_at__lt=day_end,
            end_at__gt=day_start,
        )
        .exclude(status__in=['Từ Chối', 'Đã Hủy'])
        .order_by('start_at')
    )
    slots = [
        {
            'id': b.id,
            'title': b.title,
            'status': b.status,
            'start_at': timezone.localtime(b.start_at).strftime('%H:%M'),
            'end_at': timezone.localtime(b.end_at).strftime('%H:%M'),
        }
        for b in bookings_qs
    ]
    return {
        'ok': True,
        'hall_id': hall.id,
        'hall_name': hall.name,
        'hall_status': hall.status,
        'date': target_date.strftime('%d/%m/%Y'),
        'booked_slots': slots,
    }


def create_booking_via_agent(
    user_id: int,
    hall_id: int,
    title: str,
    start_at_iso: str,
    end_at_iso: str,
    attendee: int = 1,
    confirmed: bool = False,
) -> dict:
    """Create a booking using SpaceBook's exact validation & conflict recalculation logic."""
    user = Account.objects.filter(pk=user_id, is_active=True).first()
    if not user:
        return {'ok': False, 'code': 'user_not_found'}

    hall = resolve_hall(hall_id=hall_id)
    if not hall or hall.status != 'Được sử dụng':
        return {'ok': False, 'code': 'hall_unavailable', 'message': 'Phòng họp không tồn tại hoặc đang không thể sử dụng.'}

    clean_title = (title or '').strip()
    if not clean_title:
        return {'ok': False, 'code': 'invalid_title', 'message': 'Vui lòng cung cấp tiêu đề cuộc họp.'}

    tz = timezone.get_current_timezone()
    try:
        start_at = datetime.fromisoformat(start_at_iso)
        end_at = datetime.fromisoformat(end_at_iso)
        if timezone.is_naive(start_at):
            start_at = timezone.make_aware(start_at, tz)
        if timezone.is_naive(end_at):
            end_at = timezone.make_aware(end_at, tz)
    except ValueError:
        return {'ok': False, 'code': 'invalid_datetime', 'message': 'Thời gian bắt đầu hoặc kết thúc không hợp lệ.'}

    if end_at <= start_at:
        return {'ok': False, 'code': 'invalid_range', 'message': 'Thời gian kết thúc phải sau thời gian bắt đầu.'}

    if not confirmed:
        return {
            'ok': False,
            'code': 'confirmation_required',
            'requires_confirmation': True,
            'message': (
                f'Xác nhận đặt phòng {hall.name} cho "{clean_title}" '
                f'từ {timezone.localtime(start_at):%H:%M %d/%m} đến {timezone.localtime(end_at):%H:%M %d/%m}?'
            ),
        }

    with transaction.atomic():
        Hall.objects.select_for_update().get(pk=hall.pk)
        availability = slot_availability(hall.pk, start_at, end_at)
        if availability['state'] == 'booked':
            return {'ok': False, 'code': 'booked', 'message': availability['message']}
        is_conflicted = availability['state'] == 'pending_overlap'
        booking = Booking.objects.create(
            title=clean_title,
            attendee=max(1, int(attendee or 1)),
            status='Chưa Duyệt',
            user=user,
            hall=hall,
            start_at=start_at,
            end_at=end_at,
            conflict=is_conflicted,
        )
        MeetingParticipant.objects.create(
            booking=booking,
            user=user,
            role='HOST',
            invite_status='ACCEPTED',
            responded_at=timezone.now(),
        )
        if is_conflicted:
            recalculate_all_conflicts([hall.pk])

    return {
        'ok': True,
        'code': 'booking_created',
        'booking_id': booking.id,
        'conflict': is_conflicted,
        'message': f'Đã tạo yêu cầu đặt phòng {hall.name} (trạng thái: Chưa Duyệt).',
    }


def cancel_booking_via_agent(user_id: int, booking_id: int, confirmed: bool = False) -> dict:
    """Cancel a booking owned by the user (or any if Admin), with confirmation."""
    user = Account.objects.filter(pk=user_id, is_active=True).first()
    if not user:
        return {'ok': False, 'code': 'user_not_found'}

    booking = Booking.objects.select_related('hall').filter(id=booking_id).first()
    if not booking:
        return {'ok': False, 'code': 'booking_not_found', 'message': 'Không tìm thấy lịch đặt phòng.'}

    if user.role != 'Admin' and booking.user_id != user.id:
        return {'ok': False, 'code': 'permission_denied', 'message': 'Chỉ người chủ trì hoặc Admin mới có quyền hủy cuộc họp này.'}

    if booking.status in ('Đã Hủy', 'Từ Chối'):
        return {'ok': True, 'code': 'already_cancelled', 'message': f'Cuộc họp "{booking.title}" đã ở trạng thái {booking.status}.'}

    if not confirmed:
        return {
            'ok': False,
            'code': 'confirmation_required',
            'requires_confirmation': True,
            'message': f'Bạn có chắc chắn muốn hủy cuộc họp "{booking.title}" tại {booking.hall.name} không?',
        }

    with transaction.atomic():
        booking.status = 'Đã Hủy'
        booking.conflict = False
        booking.save(update_fields=['status', 'conflict'])
        recalculate_all_conflicts()

    return {'ok': True, 'code': 'booking_cancelled', 'message': f'Đã hủy cuộc họp "{booking.title}".'}
