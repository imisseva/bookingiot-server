"""Meeting status, participants, and attendance inspection tools."""
from datetime import timedelta
from django.db.models import Q
from django.utils import timezone
from apps.accounts.models import Account
from apps.bookings.models import AttendanceLog, Booking, MeetingParticipant


def _user_accessible_bookings_qs(user: Account):
    qs = Booking.objects.filter(status='Duyệt').select_related('hall', 'user')
    if user.role == 'Admin':
        return qs
    return qs.filter(
        Q(user=user) | Q(participants__user=user, participants__invite_status='ACCEPTED')
    ).distinct()


def get_active_or_upcoming_meeting(user_id: int, hall_id: int | None = None) -> dict:
    """Find the current active or next upcoming approved meeting the user can view."""
    user = Account.objects.filter(pk=user_id, is_active=True).first()
    if not user:
        return {'ok': False, 'code': 'user_not_found'}

    now = timezone.now()
    qs = _user_accessible_bookings_qs(user).filter(end_at__gte=now)
    if hall_id is not None:
        qs = qs.filter(hall_id=hall_id)

    booking = qs.order_by('start_at').first()
    if not booking:
        return {
            'ok': True,
            'found': False,
            'message': 'Hiện tại bạn không có cuộc họp nào đang diễn ra hoặc sắp tới.',
        }

    is_running = booking.start_at <= now <= booking.end_at
    can_start_early = (booking.start_at - timedelta(minutes=30)) <= now < booking.start_at
    return {
        'ok': True,
        'found': True,
        'meeting': {
            'id': booking.id,
            'title': booking.title,
            'hall_id': booking.hall_id,
            'hall_name': booking.hall.name,
            'host': booking.user.fullname or booking.user.username,
            'start_at': timezone.localtime(booking.start_at).strftime('%H:%M %d/%m/%Y'),
            'end_at': timezone.localtime(booking.end_at).strftime('%H:%M %d/%m/%Y'),
            'state': 'running' if is_running else ('ready_soon' if can_start_early else 'upcoming'),
            'late_grace_minutes': booking.late_grace_minutes,
        },
    }


def get_meeting_participants_and_attendance(
    user_id: int,
    booking_id: int | None = None,
    hall_id: int | None = None,
) -> dict:
    """Return participants, invite status, and attendance/late logs if recorded in DB."""
    user = Account.objects.filter(pk=user_id, is_active=True).first()
    if not user:
        return {'ok': False, 'code': 'user_not_found'}

    now = timezone.now()
    qs = _user_accessible_bookings_qs(user)
    if booking_id is not None:
        booking = qs.filter(id=booking_id).first()
    else:
        if hall_id is not None:
            qs = qs.filter(hall_id=hall_id)
        booking = qs.filter(end_at__gte=now).order_by('start_at').first()

    if not booking:
        return {
            'ok': True,
            'found': False,
            'message': 'Không tìm thấy cuộc họp phù hợp mà bạn có quyền xem.',
        }

    participants = []
    for p in MeetingParticipant.objects.filter(booking=booking).select_related('user').order_by('role', 'user__fullname'):
        participants.append({
            'name': p.user.fullname or p.user.username,
            'role': p.role,
            'invite_status': p.invite_status,
        })

    attendance = []
    late_members = []
    for log_item in AttendanceLog.objects.filter(booking=booking).select_related('user').order_by('check_in_at'):
        name = log_item.user.fullname or log_item.user.username
        entry = {
            'name': name,
            'check_in_at': timezone.localtime(log_item.check_in_at).strftime('%H:%M') if log_item.check_in_at else None,
            'is_late': bool(log_item.is_late),
            'late_minutes': log_item.late_minutes,
            'reason': log_item.reason or '',
        }
        attendance.append(entry)
        if log_item.is_late:
            late_members.append({'name': name, 'late_minutes': log_item.late_minutes, 'reason': log_item.reason or ''})

    return {
        'ok': True,
        'found': True,
        'meeting_id': booking.id,
        'title': booking.title,
        'hall_name': booking.hall.name,
        'start_at': timezone.localtime(booking.start_at).strftime('%H:%M %d/%m/%Y'),
        'is_running': booking.start_at <= now <= booking.end_at,
        'participants': participants,
        'attendance': attendance,
        'late_members': late_members,
    }
