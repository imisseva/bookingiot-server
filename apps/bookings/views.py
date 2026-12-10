from datetime import datetime, date, time as dt_time, timedelta
from django.http import JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db import transaction
from django.utils import timezone
from apps.halls.models import Hall
from apps.accounts.models import Account
from apps.accounts.decorators import admin_required
from .models import Booking, MeetingParticipant, AttendanceLog
from .services import slot_availability, recalculate_all_conflicts
from .services import notify_displaced_bookings, process_booking_deadlines
from apps.notifications.services import (
    notify_booking_created,
    notify_booking_status_updated,
    notify_meeting_invitation,
    notify_invite_responded,
)
from spacebook.context_processors import invalidate_pending_invites_cache


def _parse_booking_datetimes(request):
    """
    Hỗ trợ nhập khung giờ theo:
    1) `start_at` và `end_at` (datetime-local: YYYY-MM-DDTHH:MM)
    2) Hoặc `Date` + `Session` (Sáng/Chiều/Tối) tương thích ngược.
    """
    start_str = request.POST.get('start_at', '').strip()
    end_str = request.POST.get('end_at', '').strip()

    tz = timezone.get_current_timezone()

    if start_str and end_str:
        try:
            start_dt = datetime.fromisoformat(start_str)
            end_dt = datetime.fromisoformat(end_str)
            if timezone.is_naive(start_dt):
                start_dt = timezone.make_aware(start_dt, tz)
            if timezone.is_naive(end_dt):
                end_dt = timezone.make_aware(end_dt, tz)
            return start_dt, end_dt
        except ValueError:
            return None, None

    # Fallback cho Date + Session
    booking_date_str = request.POST.get('Date', '').strip()
    session = request.POST.get('Session', 'Sáng').strip()
    if booking_date_str:
        try:
            d = date.fromisoformat(booking_date_str)
            session_map = {
                'Sáng': (dt_time(7, 30), dt_time(11, 30)),
                'Chiều': (dt_time(13, 30), dt_time(17, 30)),
                'Tối': (dt_time(18, 0), dt_time(21, 30)),
            }
            s_t, e_t = session_map.get(session, (dt_time(8, 0), dt_time(11, 0)))
            start_dt = timezone.make_aware(datetime.combine(d, s_t), tz)
            end_dt = timezone.make_aware(datetime.combine(d, e_t), tz)
            return start_dt, end_dt
        except ValueError:
            return None, None

    return None, None


@login_required
def dashboard_view(request):
    # Nếu là Admin thì chuyển hướng về Bảng điều khiển Quản trị viên
    if request.user.role == 'Admin':
        return redirect('admin_dashboard')
    return redirect('halls_list')


@login_required
def my_bookings_view(request):
    if request.user.role == 'Admin':
        return redirect('admin_bookings_list')
    process_booking_deadlines()

    my_bookings = list(
        Booking.objects.filter(user=request.user)
        .select_related('hall')
        .prefetch_related('participants', 'attendance_logs')
        .order_by('-created_at')
    )
    pending_ids = [b for b in my_bookings if b.status == 'Chưa Duyệt']
    for b in my_bookings:
        b.has_approved_conflict = False
    if pending_ids:
        buffer_td = timedelta(minutes=30)
        approved_ranges = list(
            Booking.objects.filter(
                hall_id__in={b.hall_id for b in pending_ids},
                status='Duyệt',
                start_at__lt=max(b.end_at for b in pending_ids) + buffer_td,
                end_at__gt=min(b.start_at for b in pending_ids) - buffer_td,
            ).values('hall_id', 'start_at', 'end_at')
        )
        for b in pending_ids:
            b.has_approved_conflict = any(
                a['hall_id'] == b.hall_id
                and a['start_at'] < b.end_at + buffer_td
                and a['end_at'] > b.start_at - buffer_td
                for a in approved_ranges
            )

    total_count = len(my_bookings)
    approved_count = sum(1 for b in my_bookings if b.status == 'Duyệt')
    pending_count = sum(1 for b in my_bookings if b.status in ('Chưa Duyệt', 'Chờ Duyệt'))
    conflict_count = sum(1 for b in my_bookings if b.conflict)

    return render(request, 'bookings/my_bookings.html', {
        'my_bookings': my_bookings,
        'total_count': total_count,
        'approved_count': approved_count,
        'pending_count': pending_count,
        'conflict_count': conflict_count,
    })


@login_required
def invitations_view(request):
    if request.user.role == 'Admin':
        return redirect('admin_dashboard')

    invitations = list(
        MeetingParticipant.objects.filter(user=request.user)
        .exclude(role='HOST')
        .select_related('booking', 'booking__hall', 'booking__user')
        .order_by('-invited_at')
    )

    total_invites = len(invitations)
    pending_count = sum(1 for p in invitations if p.invite_status == 'PENDING')
    accepted_count = sum(1 for p in invitations if p.invite_status == 'ACCEPTED')
    declined_count = sum(1 for p in invitations if p.invite_status == 'DECLINED')

    return render(request, 'bookings/invitations.html', {
        'invitations': invitations,
        'total_invites': total_invites,
        'pending_count': pending_count,
        'accepted_count': accepted_count,
        'declined_count': declined_count,
    })


@login_required
def calendar_view(request):
    process_booking_deadlines()
    halls = list(Hall.objects.all().order_by('name'))
    hall_id = request.GET.get('hall_id')
    mode = request.GET.get('mode', 'week')
    if mode not in ('week', 'day', 'all'):
        mode = 'week'

    approved_qs = Booking.objects.filter(status='Duyệt')\
        .select_related('user', 'hall')\
        .prefetch_related('participants', 'attendance_logs')\
        .order_by('start_at')

    selected_hall = None
    if hall_id:
        try:
            hall_id_int = int(hall_id)
            approved_qs = approved_qs.filter(hall_id=hall_id_int)
            selected_hall = next((h for h in halls if h.id == hall_id_int), None)
        except (ValueError, TypeError):
            pass

    approved_bookings = list(approved_qs)
    total_approved = len(approved_bookings)

    now = timezone.now()
    today_date = timezone.localdate(now)
    date_str = request.GET.get('date', '')
    try:
        ref_date = date.fromisoformat(date_str) if date_str else today_date
    except ValueError:
        ref_date = today_date

    weekday_labels = ['Thứ 2', 'Thứ 3', 'Thứ 4', 'Thứ 5', 'Thứ 6', 'Thứ 7', 'Chủ nhật']
    week_start = ref_date - timedelta(days=ref_date.weekday())
    week_end = week_start + timedelta(days=6)
    step_days = 1 if mode == 'day' else 7
    prev_date = (ref_date - timedelta(days=step_days)).isoformat()
    next_date = (ref_date + timedelta(days=step_days)).isoformat()

    week_days = []
    for offset in range(7):
        d = week_start + timedelta(days=offset)
        day_items = [
            b for b in approved_bookings
            if timezone.localdate(b.start_at) <= d <= timezone.localdate(b.end_at - timedelta(microseconds=1))
        ]
        week_days.append({
            'date': d,
            'label': weekday_labels[offset],
            'is_today': d == today_date,
            'bookings': day_items,
        })

    day_bookings = [
        b for b in approved_bookings
        if timezone.localdate(b.start_at) <= ref_date <= timezone.localdate(b.end_at - timedelta(microseconds=1))
    ]
    day_label = f"{weekday_labels[ref_date.weekday()]}, {ref_date.strftime('%d/%m/%Y')}"

    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    today_end = today_start + timedelta(days=1)
    today_count = sum(1 for b in approved_bookings if today_start <= b.start_at <= today_end)

    return render(request, 'bookings/calendar.html', {
        'approved_bookings': list(reversed(approved_bookings)),
        'halls': halls,
        'selected_hall': selected_hall,
        'total_approved': total_approved,
        'today_count': today_count,
        'mode': mode,
        'ref_date': ref_date,
        'today_date': today_date,
        'week_start': week_start,
        'week_end': week_end,
        'week_days': week_days,
        'day_bookings': day_bookings,
        'day_label': day_label,
        'prev_date': prev_date,
        'next_date': next_date,
    })



def _load_admin_conflicts(rows):
    active = [row for row in rows if row.status in ('Chưa Duyệt', 'Duyệt')]
    if not active:
        return
    buffer_td = timedelta(minutes=30)
    candidates = Booking.objects.filter(
        hall_id__in={row.hall_id for row in active},
        status__in=['Chưa Duyệt', 'Duyệt'],
        start_at__lt=max(row.end_at for row in active) + buffer_td,
        end_at__gt=min(row.start_at for row in active) - buffer_td,
    ).only('title', 'hall_id', 'status', 'start_at', 'end_at').order_by('start_at', 'pk')
    by_hall = {}
    for candidate in candidates:
        by_hall.setdefault(candidate.hall_id, []).append(candidate)
    for row in active:
        row.approved_overlaps = []
        row.waiting_overlaps = 0
        for other in by_hall.get(row.hall_id, []):
            if other.start_at >= row.end_at + buffer_td:
                break
            if other.pk == row.pk or other.end_at <= row.start_at - buffer_td:
                continue
            if other.status == 'Duyệt':
                row.approved_overlaps.append(other)
            else:
                row.waiting_overlaps += 1


@admin_required
def admin_dashboard_view(request):
    process_booking_deadlines()
    """
    Cổng Bảng Điều Khiển Quản Trị Hệ Thống Dành Riêng Cho Admin:
    - Trung tâm phê duyệt đơn mượn phòng (duyệt / từ chối 1 chạm)
    - Xử lý cảnh báo xung đột lịch
    - Giám sát trạng thái phòng họp & kết nối phần cứng IoT (Node Pi Online/Offline)
    - Xem nhanh nhật ký quét mặt mở cửa & người lạ gần đây
    """
    now = timezone.now()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    today_end = today_start + timedelta(days=1)

    pending_bookings = list(
        Booking.objects.filter(status='Chưa Duyệt')
        .select_related('user', 'hall')
        .order_by('-conflict', 'start_at')
    )
    _load_admin_conflicts(pending_bookings)
    pending_bookings.sort(key=lambda b: (not b.approved_overlaps, not b.waiting_overlaps, b.start_at))
    conflicted_count = sum(1 for b in pending_bookings if b.approved_overlaps or b.waiting_overlaps)

    today_bookings = list(
        Booking.objects.filter(
            status='Duyệt',
            start_at__gte=today_start,
            start_at__lt=today_end
        ).select_related('user', 'hall').order_by('start_at')
    )

    halls = list(
        Hall.objects.select_related('node')
        .all()
        .order_by('name')
    )
    total_halls = len(halls)
    active_halls = sum(1 for h in halls if h.status == 'Được sử dụng')

    nodes = []
    for h in halls:
        try:
            node = h.node
        except Exception:
            node = None
        if node is not None:
            nodes.append(node)
    total_nodes = len(nodes)
    online_nodes = sum(1 for n in nodes if n.is_online)

    return render(request, 'admin/dashboard.html', {
        'pending_bookings': pending_bookings,
        'conflicted_count': conflicted_count,
        'today_bookings': today_bookings,
        'halls': halls,
        'total_halls': total_halls,
        'active_halls': active_halls,
        'total_nodes': total_nodes,
        'online_nodes': online_nodes,
    })


@login_required
def booking_availability(request):
    try:
        hall_id = int(request.GET['hall_id'])
        start, end = [datetime.fromisoformat(request.GET[key]) for key in ('start_at', 'end_at')]
        start, end = [timezone.make_aware(t) if timezone.is_naive(t) else t for t in (start, end)]
        if end <= start:
            raise ValueError
    except (KeyError, ValueError):
        return JsonResponse({'error': 'Khung giờ không hợp lệ.'}, status=400)
    exclude_id = request.GET.get('booking_id')
    if exclude_id:
        exclude_id = get_object_or_404(Booking, pk=exclude_id, user=request.user).pk
    return JsonResponse(slot_availability(hall_id, start, end, exclude_id))


@login_required
def booking_create(request, booking_id=None):
    is_json = (
        request.headers.get('Accept') == 'application/json'
        or request.GET.get('format') == 'json'
        or request.content_type == 'application/json'
    )
    halls = Hall.objects.filter(status='Được sử dụng').order_by('name')
    selected_hall_id = request.GET.get('hall_id', '')

    now = timezone.localtime(timezone.now())
    default_start = (now + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
    default_end = default_start + timedelta(hours=2)

    existing = None
    if booking_id is not None:
        existing = get_object_or_404(Booking, pk=booking_id, user=request.user)
        if existing.status != 'Chưa Duyệt':
            return JsonResponse({'error': 'Yêu cầu này không còn chờ duyệt.'}, status=409)
        if request.method == 'GET':
            draft = {
                'id': existing.pk, 'hall_id': existing.hall_id, 'title': existing.title,
                'content': existing.content or '', 'company': existing.company or '',
                'attendee': existing.attendee, 'late_grace_minutes': existing.late_grace_minutes,
                'start_at': timezone.localtime(existing.start_at).strftime('%Y-%m-%dT%H:%M'),
                'end_at': timezone.localtime(existing.end_at).strftime('%Y-%m-%dT%H:%M'),
            }
            if is_json:
                return JsonResponse(draft)
            return render(request, 'bookings/create.html', dict(draft, halls=halls,
                selected_hall_id=str(existing.hall_id), default_start=draft['start_at'], default_end=draft['end_at']))

    if request.method == 'POST':
        post_data = request.POST
        if is_json and request.content_type == 'application/json' and request.body:
            try:
                import json
                post_data = json.loads(request.body.decode('utf-8'))
            except Exception:
                pass

        title = str(post_data.get('Title') or post_data.get('title') or '').strip()
        content = str(post_data.get('Content') or post_data.get('content') or '').strip()
        requirement = str(post_data.get('Requirement') or post_data.get('requirement') or '').strip()
        company = str(post_data.get('Company') or post_data.get('company') or '').strip()
        attendee_raw = post_data.get('Attendee') or post_data.get('attendee') or 1
        late_grace_raw = post_data.get('late_grace_minutes') or 15
        hall_id = post_data.get('Id_hall') or post_data.get('hall_id')

        if not title:
            err = 'Vui lòng nhập tiêu đề cuộc họp.'
            if is_json: return JsonResponse({'success': False, 'error': err}, status=400)
            messages.error(request, err)
            return render(request, 'bookings/create.html', locals())

        if not hall_id:
            err = 'Vui lòng chọn phòng họp.'
            if is_json: return JsonResponse({'success': False, 'error': err}, status=400)
            messages.error(request, err)
            return render(request, 'bookings/create.html', locals())

        try:
            attendee = max(1, int(attendee_raw))
        except (ValueError, TypeError):
            attendee = 1

        try:
            late_grace_minutes = max(0, int(late_grace_raw))
        except (ValueError, TypeError):
            late_grace_minutes = 15

        start_str = str(post_data.get('start_at') or post_data.get('Start_at') or '').strip()
        end_str = str(post_data.get('end_at') or post_data.get('End_at') or '').strip()
        tz = timezone.get_current_timezone()
        start_at = None
        end_at = None
        if start_str and end_str:
            try:
                start_at = datetime.fromisoformat(start_str)
                end_at = datetime.fromisoformat(end_str)
                if timezone.is_naive(start_at): start_at = timezone.make_aware(start_at, tz)
                if timezone.is_naive(end_at): end_at = timezone.make_aware(end_at, tz)
            except ValueError:
                pass

        if not start_at or not end_at:
            start_at, end_at = _parse_booking_datetimes(request)

        if not start_at or not end_at:
            err = 'Thời gian bắt đầu và kết thúc không hợp lệ.'
            if is_json: return JsonResponse({'success': False, 'error': err}, status=400)
            messages.error(request, err)
            return render(request, 'bookings/create.html', locals())

        if end_at <= start_at:
            err = 'Thời gian kết thúc phải lớn hơn thời gian bắt đầu.'
            if is_json: return JsonResponse({'success': False, 'error': err}, status=400)
            messages.error(request, err)
            return render(request, 'bookings/create.html', locals())

        try:
            with transaction.atomic():
                hall_ids = {int(hall_id)}
                if existing:
                    hall_ids.add(existing.hall_id)
                list(Hall.objects.select_for_update().filter(pk__in=hall_ids).order_by('pk'))
                if existing:
                    existing = Booking.objects.select_for_update().get(pk=booking_id, user=request.user)
                    if existing.status != 'Chưa Duyệt' or existing.hall_id not in hall_ids:
                        return JsonResponse({'error': 'Yêu cầu vừa thay đổi. Vui lòng mở lại.'}, status=409)
                availability = slot_availability(hall_id, start_at, end_at, booking_id)
                if availability['state'] == 'booked':
                    if is_json:
                        return JsonResponse(dict(availability, success=False, error=availability['message']), status=409)
                    messages.error(request, availability['message'])
                    return render(request, 'bookings/create.html', dict(locals(), default_start=start_str,
                        default_end=end_str, selected_hall_id=str(hall_id)))
                is_conflicted = availability['state'] == 'pending_overlap'
                booking = existing or Booking(user=request.user)
                booking.title, booking.content, booking.company = title, content, company
                if not existing:
                    booking.requirement = requirement
                booking.attendee, booking.late_grace_minutes = attendee, late_grace_minutes
                booking.hall_id, booking.start_at, booking.end_at = hall_id, start_at, end_at
                booking.status, booking.conflict = 'Chưa Duyệt', is_conflicted
                booking.save()
                if not existing:
                    MeetingParticipant.objects.create(booking=booking, user=request.user, role='HOST',
                        invite_status='ACCEPTED', responded_at=timezone.now())
                if is_conflicted or existing:
                    recalculate_all_conflicts(hall_ids)

            if not existing:
                try:
                    notify_booking_created(booking, is_conflicted=is_conflicted)
                except Exception:
                    pass

            msg = (
                'Đã gửi đăng ký phòng họp (Đang chờ Admin duyệt), nhưng lưu ý: Khung giờ này đang trùng với một cuộc họp khác!'
                if is_conflicted
                else 'Gửi yêu cầu đăng ký phòng họp thành công! Sau khi Admin duyệt, bạn sẽ nhận được thông báo để thêm thành viên vào họp.'
            )

            if is_json:
                return JsonResponse({
                    'success': True,
                    'booking_id': booking.id,
                    'conflict': is_conflicted,
                    'message': msg,
                })

            if is_conflicted:
                messages.warning(request, msg)
            else:
                messages.success(request, msg)

            return redirect('/dashboard/?tab=mybookings')

        except Exception as e:
            err = f'Đã có lỗi xảy ra: {str(e)}'
            if is_json: return JsonResponse({'success': False, 'error': err}, status=500)
            messages.error(request, err)

    return render(request, 'bookings/create.html', {
        'halls': halls,
        'selected_hall_id': selected_hall_id,
        'default_start': default_start.strftime('%Y-%m-%dT%H:%M'),
        'default_end': default_end.strftime('%Y-%m-%dT%H:%M'),
        'today': str(date.today()),
    })


@admin_required
def admin_booking_list(request):
    from django.core.paginator import Paginator
    process_booking_deadlines()
    status_filter = request.GET.get('status', '')
    hall_filter = request.GET.get('hall_id', '')

    bookings = (
        Booking.objects.filter(end_at__gte=timezone.now())
        .select_related('user', 'hall')
        .prefetch_related('participants')
    )

    if status_filter:
        bookings = bookings.filter(status=status_filter)
    if hall_filter:
        bookings = bookings.filter(hall_id=hall_filter)

    bookings = bookings.order_by('-created_at')
    halls = Hall.objects.all().order_by('name')

    paginator = Paginator(bookings, 8)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)
    page_obj.object_list = list(page_obj.object_list)
    _load_admin_conflicts(page_obj.object_list)

    query_params = request.GET.copy()
    if 'page' in query_params:
        del query_params['page']
    query_string = query_params.urlencode()

    return render(request, 'admin/bookings/index.html', {
        'bookings': page_obj,
        'page_obj': page_obj,
        'query_string': query_string,
        'halls': halls,
        'current_status': status_filter,
        'current_hall': hall_filter,
        'status_choices': ['Chưa Duyệt', 'Duyệt', 'Từ Chối', 'Đã Hủy']
    })


@admin_required
@transaction.atomic
def admin_booking_update_status(request, booking_id):
    booking = get_object_or_404(Booking, id=booking_id)
    if request.method == 'POST':
        locked_hall_id = booking.hall_id
        Hall.objects.select_for_update().get(pk=locked_hall_id)
        booking = Booking.objects.select_for_update().get(pk=booking_id)
        if booking.hall_id != locked_hall_id:
            messages.error(request, 'Yêu cầu vừa đổi phòng. Vui lòng kiểm tra lại.')
            return redirect('admin_bookings_list')
        new_status = request.POST.get('status')

        if booking.status == 'Đã Hủy':
            err_msg = 'Đơn đặt phòng này đã bị hủy, không thể duyệt hoặc thay đổi trạng thái.'
            if (
                request.headers.get('Accept') == 'application/json'
                or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
                or request.GET.get('format') == 'json'
            ):
                return JsonResponse({'ok': False, 'success': False, 'error': err_msg}, status=400)
            messages.error(request, err_msg)
            return redirect('admin_bookings_list')

        if new_status in ['Duyệt', 'Chưa Duyệt', 'Từ Chối', 'Đã Hủy']:
            if new_status == 'Duyệt':
                # Chặn tuyệt đối nếu đã có cuộc họp khác được Duyệt tại cùng phòng và trùng khung giờ (kể cả +30p sau kết thúc)
                buffer_td = timedelta(minutes=30)
                conflicting_approved = Booking.objects.filter(
                    hall_id=booking.hall_id,
                    status='Duyệt',
                    start_at__lt=booking.end_at + buffer_td,
                    end_at__gt=booking.start_at - buffer_td,
                ).exclude(id=booking.id).first()

                if conflicting_approved:
                    effective_end = conflicting_approved.end_at + buffer_td
                    err_msg = (
                        f"Không thể duyệt! Phòng họp '{booking.hall.name}' đã có cuộc họp "
                        f"'{conflicting_approved.title}' ({timezone.localtime(conflicting_approved.start_at).strftime('%H:%M %d/%m')} - "
                        f"{timezone.localtime(conflicting_approved.end_at).strftime('%H:%M %d/%m')}, trống lại từ {timezone.localtime(effective_end).strftime('%H:%M')} +30p) được duyệt trong khung giờ này."
                    )
                    if (
                        request.headers.get('Accept') == 'application/json'
                        or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
                        or request.GET.get('format') == 'json'
                    ):
                        return JsonResponse({'ok': False, 'success': False, 'error': err_msg}, status=400)
                    messages.error(request, err_msg)
                    return redirect('admin_bookings_list')

            old_status = booking.status
            booking.status = new_status
            if new_status == 'Duyệt':
                booking.approved_by = request.user
                booking.approved_at = timezone.now()
            booking.save()

            # Đảm bảo người tạo đơn có bản ghi HOST trong MeetingParticipant
            if new_status == 'Duyệt':
                MeetingParticipant.objects.get_or_create(
                    booking=booking,
                    user=booking.user,
                    defaults={
                        'role': 'HOST',
                        'invite_status': 'ACCEPTED',
                        'responded_at': timezone.now()
                    }
                )

            displaced = []
            if new_status == 'Duyệt' and old_status != new_status:
                displaced = notify_displaced_bookings(booking)
            recalculate_all_conflicts([booking.hall_id])

            transaction.on_commit(lambda: notify_booking_status_updated(booking, old_status, new_status), robust=True)

            messages.success(
                request,
                f'Đã cập nhật trạng thái cuộc họp "{booking.title}" thành "{new_status}" và gửi thông báo cho người chủ trì!'
            )
            if displaced:
                conflict_names = ', '.join(
                    f'#{c.id} "{c.title}" ({c.user.fullname}, {timezone.localtime(c.start_at):%H:%M}–{timezone.localtime(c.end_at):%H:%M})'
                    for c in displaced
                )
                messages.warning(
                    request,
                    f'Lưu ý: Có {len(displaced)} lịch chờ bị trùng giờ với lịch vừa duyệt (đã gửi thông báo đổi giờ cho người đặt): {conflict_names}.'
                )
        else:
            messages.error(request, 'Trạng thái không hợp lệ.')

    next_url = request.POST.get('next') or request.GET.get('next')
    if next_url:
        return redirect(next_url)
    return redirect('admin_bookings_list')


@login_required
@transaction.atomic
def booking_cancel_view(request, booking_id):
    """Cho phép chủ đơn (hoặc Admin) hủy lịch 'Chưa Duyệt' / 'Duyệt' chưa kết thúc."""
    if request.method != 'POST':
        return redirect('my_bookings')

    is_json = (
        request.headers.get('Accept') == 'application/json'
        or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
        or request.GET.get('format') == 'json'
    )
    booking = get_object_or_404(Booking.objects.select_for_update(), pk=booking_id)

    if booking.user_id != request.user.id and request.user.role != 'Admin':
        err_msg = 'Bạn không có quyền hủy lịch đặt phòng này.'
        if is_json:
            return JsonResponse({'ok': False, 'success': False, 'error': err_msg}, status=403)
        messages.error(request, err_msg)
        return redirect('my_bookings')

    now = timezone.now()
    if booking.status not in ('Chưa Duyệt', 'Duyệt') or booking.end_at <= now:
        err_msg = 'Chỉ có thể hủy lịch đang chờ duyệt hoặc đã duyệt và chưa kết thúc.'
        if is_json:
            return JsonResponse({'ok': False, 'success': False, 'error': err_msg}, status=400)
        messages.error(request, err_msg)
        return redirect('my_bookings')

    old_status = booking.status
    booking.status = 'Đã Hủy'
    booking.conflict = False
    booking.save(update_fields=['status', 'conflict'])
    recalculate_all_conflicts([booking.hall_id])

    from apps.notifications.services import enqueue_notification
    time_range = f"{timezone.localtime(booking.start_at):%H:%M %d/%m} - {timezone.localtime(booking.end_at):%H:%M %d/%m}"
    if old_status == 'Duyệt':
        for p in booking.participants.filter(invite_status='ACCEPTED').exclude(user_id=booking.user_id).select_related('user'):
            enqueue_notification(
                recipient_user=p.user,
                recipient_email=p.user.email or '',
                subject=f'Cuộc họp "{booking.title}" đã bị hủy',
                message=f'Chủ trì đã hủy cuộc họp "{booking.title}" tại {booking.hall.name} ({time_range}).',
                notification_type='GENERAL',
                action_url='/invitations/',
            )

    msg = f'Đã hủy lịch "{booking.title}" và giải phóng khung giờ.'
    if is_json:
        return JsonResponse({'ok': True, 'success': True, 'message': msg, 'status': booking.status})
    messages.success(request, msg)
    next_url = request.POST.get('next')
    return redirect(next_url or 'my_bookings')


@login_required
def booking_manage_view(request, booking_id):
    """
    Trang Quản lý cuộc họp dành cho Người chủ trì (Host) hoặc Admin:
    - Thêm thành viên & gửi lời mời qua WebSocket + Email
    - Theo dõi ai đã bấm Accept / Decline
    - Xem bảng Điểm danh giờ vào / giờ ra (tô đỏ người đến trễ)
    - Xem cảnh báo người lạ ở cửa và bấm duyệt mở cửa từ xa
    """
    booking = get_object_or_404(
        Booking.objects.select_related('hall', 'user', 'hall__node'),
        id=booking_id
    )

    if request.user.id != booking.user_id and request.user.role != 'Admin':
        messages.error(request, 'Chỉ Người chủ trì cuộc họp hoặc Admin mới có quyền quản lý cuộc họp này.')
        return redirect('dashboard')

    participants = list(booking.participants.select_related('user').order_by('role', 'invited_at'))
    existing_user_ids = [p.user_id for p in participants]
    available_users = list(
        Account.objects.exclude(id__in=existing_user_ids)
        .exclude(role='Admin')
        .order_by('fullname')
    )

    # Ghép thông tin AttendanceLog vào danh sách thành viên để hiển thị trực quan
    logs_by_user = {
        log.user_id: log
        for log in booking.attendance_logs.select_related('user').all()
    }

    participant_rows = []
    for p in participants:
        log = logs_by_user.get(p.user_id)
        participant_rows.append({
            'participant': p,
            'log': log,
        })

    # Lấy danh sách sự kiện quét cửa / cảnh báo người lạ của cuộc họp này
    access_events = list(booking.access_events.select_related('matched_user', 'approved_by').order_by('-created_at')[:20])

    # Thống kê nhanh (tính trực tiếp trên RAM, tránh 4 câu COUNT thừa lên DB)
    stats = {
        'total_invited': len(participants),
        'accepted': sum(1 for p in participants if p.invite_status == 'ACCEPTED'),
        'pending': sum(1 for p in participants if p.invite_status == 'PENDING'),
        'declined': sum(1 for p in participants if p.invite_status == 'DECLINED'),
        'checked_in': sum(1 for l in logs_by_user.values() if l.check_in_at),
        'late_count': sum(1 for l in logs_by_user.values() if l.is_late),
    }

    if request.headers.get('Accept') == 'application/json' or request.GET.get('format') == 'json':
        return JsonResponse({
            'booking': {
                'id': booking.id,
                'title': booking.title,
                'hall_id': booking.hall.id,
                'hall_name': booking.hall.name,
                'start_at': timezone.localtime(booking.start_at).strftime('%H:%M %d/%m'),
                'end_at': timezone.localtime(booking.end_at).strftime('%H:%M %d/%m'),
                'status': booking.status,
                'content': booking.content or '',
                'host': getattr(booking.user, 'fullname', '') or booking.user.username,
                'is_host': request.user.id == booking.user_id or getattr(request.user, 'role', '') == 'Admin',
            },
            'stats': stats,
            'participants': [
                {
                    'participant_id': r['participant'].id,
                    'user_id': r['participant'].user_id,
                    'name': getattr(r['participant'].user, 'fullname', '') or r['participant'].user.username,
                    'email': getattr(r['participant'].user, 'email', '') or '',
                    'role': 'Chủ trì' if r['participant'].role == 'HOST' else 'Thành viên',
                    'invite_status': r['participant'].invite_status,
                    'decline_reason': r['participant'].decline_reason or '',
                    'attendance': {
                        'check_in_at': timezone.localtime(r['log'].check_in_at).strftime('%H:%M %d/%m') if r['log'] and r['log'].check_in_at else None,
                        'check_out_at': timezone.localtime(r['log'].check_out_at).strftime('%H:%M %d/%m') if r['log'] and r['log'].check_out_at else None,
                        'is_late': r['log'].is_late if r['log'] else False,
                        'late_minutes': r['log'].late_minutes if r['log'] else 0,
                        'reason': r['log'].reason or '' if r['log'] else '',
                    } if r['log'] else None,
                }
                for r in participant_rows
            ],
            'available_users': [
                {'id': u.id, 'fullname': getattr(u, 'fullname', '') or u.username, 'email': u.email}
                for u in available_users
            ]
        })

    return render(request, 'bookings/manage.html', {
        'booking': booking,
        'participant_rows': participant_rows,
        'available_users': available_users,
        'access_events': access_events,
        'stats': stats,
    })


@login_required
def booking_add_participants(request, booking_id):
    """
    Chủ trì thêm người vào cuộc họp (Chỉ được phép khi Admin đã Duyệt đơn).
    """
    booking = get_object_or_404(Booking, id=booking_id)

    if request.user.id != booking.user_id and request.user.role != 'Admin':
        messages.error(request, 'Bạn không có quyền thêm thành viên vào cuộc họp này.')
        return redirect('dashboard')

    if booking.status != 'Duyệt':
        err = 'Cuộc họp phải được Admin phê duyệt trước khi bạn có thể thêm thành viên!'
        if (
            request.headers.get('Accept') == 'application/json'
            or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
            or request.content_type == 'application/json'
        ):
            return JsonResponse({'ok': False, 'success': False, 'error': err}, status=400)
        messages.error(request, err)
        return redirect('booking_manage', booking_id=booking.id)

    if request.method == 'POST':
        user_ids = request.POST.getlist('user_ids')
        if not user_ids and request.POST.get('user_id'):
            user_ids = [request.POST.get('user_id')]
        if not user_ids and request.body:
            try:
                import json
                parsed = json.loads(request.body)
                if isinstance(parsed, dict):
                    if 'user_ids' in parsed:
                        user_ids = parsed['user_ids']
                    elif 'user_id' in parsed:
                        user_ids = [parsed['user_id']]
            except Exception:
                pass

        if not user_ids:
            if request.headers.get('Accept') == 'application/json' or request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'ok': False, 'error': 'Vui lòng chọn ít nhất một thành viên.'}, status=400)
            messages.warning(request, 'Vui lòng chọn ít nhất một thành viên để thêm vào cuộc họp.')
            return redirect('booking_manage', booking_id=booking.id)

        base_url = f"{request.scheme}://{request.get_host()}"
        added_count = 0
        for uid in user_ids:
            target_user = Account.objects.exclude(role='Admin').filter(id=uid).first()
            if not target_user:
                continue
            participant, created = MeetingParticipant.objects.get_or_create(
                booking=booking,
                user=target_user,
                defaults={
                    'role': 'PARTICIPANT',
                    'invite_status': 'PENDING',
                }
            )
            if created:
                added_count += 1
                invalidate_pending_invites_cache(target_user.id)
                try:
                    notify_meeting_invitation(participant, base_url=base_url)
                except Exception:
                    pass

        if added_count > 0:
            msg = f'Đã thêm {added_count} thành viên và gửi thông báo mời họp!'
            if request.headers.get('Accept') == 'application/json' or request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'ok': True, 'added_count': added_count, 'message': msg})
            messages.success(request, msg)
        else:
            msg = 'Các thành viên được chọn đã có trong danh sách cuộc họp.'
            if request.headers.get('Accept') == 'application/json' or request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return JsonResponse({'ok': True, 'added_count': 0, 'message': msg})
            messages.info(request, msg)

    return redirect('booking_manage', booking_id=booking.id)


@login_required
def booking_remove_participant(request, booking_id, participant_id):
    booking = get_object_or_404(Booking, id=booking_id)
    if request.user.id != booking.user_id and request.user.role != 'Admin':
        if request.headers.get('Accept') == 'application/json' or request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'ok': False, 'error': 'Bạn không có quyền xóa thành viên.'}, status=403)
        messages.error(request, 'Bạn không có quyền xóa thành viên.')
        return redirect('dashboard')

    # Tìm participant theo id của bản ghi MeetingParticipant hoặc fallback theo user_id
    participant = MeetingParticipant.objects.filter(booking=booking, id=participant_id).first()
    if not participant:
        participant = MeetingParticipant.objects.filter(booking=booking, user_id=participant_id).first()

    if not participant:
        if request.headers.get('Accept') == 'application/json' or request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'ok': True, 'message': 'Thành viên này đã được xóa.'})
        messages.info(request, 'Thành viên này đã được xóa hoặc không còn trong danh sách cuộc họp.')
        return redirect('booking_manage', booking_id=booking.id)

    if participant.role == 'HOST':
        if request.headers.get('Accept') == 'application/json' or request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'ok': False, 'error': 'Không thể xóa Người chủ trì khỏi cuộc họp.'}, status=400)
        messages.error(request, 'Không thể xóa Người chủ trì khỏi cuộc họp.')
    else:
        name = participant.user.fullname if participant.user else 'Thành viên'
        removed_uid = participant.user_id
        # Xóa kèm attendance log liên quan nếu có
        AttendanceLog.objects.filter(booking=booking, user=participant.user).delete()
        participant.delete()
        invalidate_pending_invites_cache(removed_uid)
        msg = f'Đã xóa {name} khỏi danh sách tham dự.'
        if request.headers.get('Accept') == 'application/json' or request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'ok': True, 'message': msg})
        messages.success(request, msg)

    return redirect('booking_manage', booking_id=booking.id)


@login_required
def meeting_invite_respond_view(request, token):
    """
    Trang để người được mời click vào link thông báo và bấm Accept (Đồng ý) hoặc Decline (Từ chối).
    """
    is_json = (
        request.headers.get('Accept') == 'application/json'
        or request.GET.get('format') == 'json'
        or request.content_type == 'application/json'
    )
    participant = get_object_or_404(
        MeetingParticipant.objects.select_related('booking', 'booking__hall', 'booking__user', 'user'),
        invite_token=token
    )

    # Yêu cầu xác thực đúng tài khoản người nhận lời mời
    if request.user.id != participant.user_id:
        if is_json:
            return JsonResponse({'success': False, 'error': 'Tài khoản không khớp với người nhận lời mời.'}, status=403)
        from django.urls import reverse
        from urllib.parse import urlencode
        query = urlencode({'next': request.path, 'switch_to': participant.user.username})
        messages.info(
            request,
            f'Vui lòng xác thực tài khoản {participant.user.fullname} (@{participant.user.username}) để xem và phản hồi lời mời họp.'
        )
        return redirect(f"{reverse('login')}?{query}")

    attendance_log = AttendanceLog.objects.filter(
        booking=participant.booking,
        user=participant.user
    ).first()

    if request.method == 'POST':
        post_data = request.POST
        if is_json and request.content_type == 'application/json' and request.body:
            try:
                import json
                post_data = json.loads(request.body.decode('utf-8'))
            except Exception:
                pass

        decision = post_data.get('decision')
        decline_reason = str(post_data.get('decline_reason') or '').strip()

        if decision in ['ACCEPTED', 'DECLINED']:
            participant.invite_status = decision
            participant.responded_at = timezone.now()
            if decision == 'DECLINED':
                participant.decline_reason = decline_reason
            participant.save()
            invalidate_pending_invites_cache(participant.user_id)

            # Đồng bộ lý do xin phép vắng vào bảng AttendanceLogs nếu có
            if decision == 'DECLINED' and decline_reason:
                log, _ = AttendanceLog.objects.get_or_create(
                    booking=participant.booking,
                    user=participant.user,
                )
                log.reason = f"[Xin phép vắng] {decline_reason}"
                log.save(update_fields=['reason'])

            try:
                notify_invite_responded(participant)
            except Exception:
                pass

            msg = (
                f'Bạn đã ĐỒNG Ý tham gia cuộc họp "{participant.booking.title}"! Khuôn mặt của bạn đã được cấp quyền mở cửa phòng {participant.booking.hall.name}.'
                if decision == 'ACCEPTED'
                else f'Bạn đã TỪ CHỐI tham gia cuộc họp "{participant.booking.title}".'
            )

            if is_json:
                return JsonResponse({
                    'success': True,
                    'decision': decision,
                    'decline_reason': decline_reason,
                    'message': msg,
                })

            if decision == 'ACCEPTED':
                messages.success(request, msg)
            else:
                messages.info(request, msg)
            return redirect('/dashboard/?tab=mybookings')

        elif decision == 'SUBMIT_REASON':
            excuse_kind = request.POST.get('excuse_kind', 'LATE').strip()
            reason_text = request.POST.get('reason_text', '').strip()

            if not reason_text:
                messages.warning(request, 'Vui lòng nhập lý do xin phép trước khi gửi.')
            else:
                prefix = '[Xin phép vắng]' if excuse_kind == 'ABSENT' else '[Xin phép đi trễ]'
                log, _ = AttendanceLog.objects.get_or_create(
                    booking=participant.booking,
                    user=participant.user,
                )
                log.reason = f"{prefix} {reason_text}"
                log.save(update_fields=['reason'])
                messages.success(request, f'Đã ghi nhận lý do {prefix.lower()} cho cuộc họp "{participant.booking.title}".')
                return redirect('meeting_invite_respond', token=token)

    return render(request, 'bookings/invite_confirm.html', {
        'participant': participant,
        'booking': participant.booking,
        'attendance_log': attendance_log,
    })
