import os
import re
import uuid
import threading
import requests
from django.utils import timezone
from django.utils.html import escape
from django.core.cache import cache
from django.core.mail import send_mail, get_connection
from django.conf import settings
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from .models import NotificationQueue

BATCH_REDIS_TTL = 86400  # Lưu tiến trình trên Redis trong 24 giờ
RECENT_BATCHES_KEY = 'notif_batch:recent_ids'


def get_batch_redis_key(batch_id):
    return f"notif_batch:{batch_id}"


def save_batch_progress(batch_data):
    if not batch_data or not batch_data.get('batch_id'):
        return batch_data
    cache.set(get_batch_redis_key(batch_data['batch_id']), batch_data, timeout=BATCH_REDIS_TTL)
    return batch_data


def get_batch_progress(batch_id):
    if not batch_id:
        return None
    return cache.get(get_batch_redis_key(batch_id))


def get_recent_batches(limit=5):
    recent_ids = cache.get(RECENT_BATCHES_KEY) or []
    batches = []
    valid_ids = []
    for bid in recent_ids:
        bdata = get_batch_progress(bid)
        if bdata:
            batches.append(bdata)
            valid_ids.append(bid)
        if len(batches) >= limit:
            break
    return batches


def _full_url(path, base_url=None):
    if not path:
        return ''
    if path.startswith('http://') or path.startswith('https://'):
        return path
    railway_domain = os.getenv('RAILWAY_PUBLIC_DOMAIN', '').strip()
    default_site = f"https://{railway_domain}" if railway_domain else 'http://localhost:8000'
    base = (base_url or getattr(settings, 'SITE_URL', '') or os.getenv('SITE_URL', '').strip() or default_site).rstrip('/')
    return f"{base}{path}" if path.startswith('/') else f"{base}/{path}"


def _build_html_email(item):
    body_html = escape(item.message or '').replace('\n', '<br>')
    cta_html = ''
    if item.action_url:
        full_link = escape(_full_url(item.action_url))
        btn_label = 'Xác nhận tham gia cuộc họp' if item.notification_type == 'MEETING_INVITE' else 'Mở trang chi tiết'
        cta_html = (
            f'<div style="margin: 22px 0 16px 0;">'
            f'<a href="{full_link}" style="display:inline-block;background:#0f172a;color:#ffffff;'
            f'text-decoration:none;padding:11px 22px;border-radius:8px;font-weight:600;font-size:14px;">'
            f'{btn_label}</a></div>'
            f'<div style="font-size:12px;color:#64748b;word-break:break-all;">'
            f'Hoặc truy cập đường dẫn: <a href="{full_link}" style="color:#2563eb;">{full_link}</a></div>'
        )
    return (
        f'<div style="font-family:Inter,-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;'
        f'max-width:560px;margin:0 auto;padding:24px;border:1px solid #e2e8f0;border-radius:12px;color:#1e293b;line-height:1.6;">'
        f'<div style="font-size:12px;font-weight:700;letter-spacing:0.06em;color:#64748b;text-transform:uppercase;margin-bottom:8px;">SpaceBook IoT</div>'
        f'<h3 style="margin:0 0 16px 0;font-size:17px;color:#0f172a;">{escape(item.subject)}</h3>'
        f'<div style="font-size:14px;color:#334155;">{body_html}</div>'
        f'{cta_html}'
        f'</div>'
    )


def _parse_sender(from_email):
    raw = (from_email or '').strip()
    m = re.match(r'^(.+?)\s*<([^>]+)>$', raw)
    if m:
        return m.group(1).strip().strip('"'), m.group(2).strip()
    return 'SpaceBook IoT', raw


def _send_email_message(subject, message, html_message, recipient_email, connection=None):
    webhook_url = os.getenv('EMAIL_WEBHOOK_URL', '').strip()
    if webhook_url:
        payload = {
            'to': recipient_email,
            'subject': subject,
            'text': message,
            'html': html_message,
        }
        webhook_secret = os.getenv('EMAIL_WEBHOOK_SECRET', '').strip()
        if webhook_secret:
            payload['secret'] = webhook_secret
        resp = requests.post(webhook_url, json=payload, timeout=15)
        if resp.status_code >= 400:
            raise RuntimeError(f"Email webhook error {resp.status_code}: {resp.text[:300]}")
        try:
            body = resp.json()
        except ValueError as exc:
            raise RuntimeError(f"Email webhook returned non-JSON ({resp.status_code}): {resp.text[:200]}") from exc
        if not isinstance(body, dict) or not body.get('ok'):
            raise RuntimeError(f"Email webhook rejected: {body if isinstance(body, dict) else resp.text[:200]}")
        return

    brevo_api_key = os.getenv('BREVO_API_KEY', '').strip()
    if brevo_api_key:
        sender_name, sender_email = _parse_sender(getattr(settings, 'DEFAULT_FROM_EMAIL', ''))
        resp = requests.post(
            'https://api.brevo.com/v3/smtp/email',
            headers={
                'api-key': brevo_api_key,
                'Content-Type': 'application/json',
                'Accept': 'application/json',
            },
            json={
                'sender': {'name': sender_name, 'email': sender_email},
                'to': [{'email': recipient_email}],
                'subject': subject,
                'textContent': message,
                'htmlContent': html_message,
            },
            timeout=10,
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"Brevo API error {resp.status_code}: {resp.text[:300]}")
        return

    send_mail(
        subject=subject,
        message=message,
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[recipient_email],
        html_message=html_message,
        fail_silently=False,
        connection=connection,
    )


def _process_queue_item(item_id, websocket_target_group=None, websocket_payload=None, connection=None):
    """
    Hàm xử lý tác vụ trong hàng đợi (NotificationQueue):
    1. Gửi Email thông báo (Brevo HTTP API nếu có BREVO_API_KEY, mặc định Django SMTP)
    2. Đẩy sự kiện thời gian thực qua WebSocket Channel Layer
    3. Cập nhật trạng thái SENT / FAILED
    """
    try:
        item = NotificationQueue.objects.get(id=item_id)
        item.status = 'PROCESSING'
        item.save(update_fields=['status'])

        # 1. Gửi Email thông báo (kèm HTML nút bấm 1-click)
        if item.recipient_email:
            _send_email_message(
                subject=f"{settings.EMAIL_SUBJECT_PREFIX}{item.subject}",
                message=item.message,
                html_message=_build_html_email(item),
                recipient_email=item.recipient_email,
                connection=connection,
            )

        # 2. Đẩy thông báo thời gian thực qua WebSocket
        if websocket_target_group and websocket_payload:
            channel_layer = get_channel_layer()
            if channel_layer:
                async_to_sync(channel_layer.group_send)(
                    websocket_target_group,
                    {
                        'type': 'broadcast_notification',
                        'data': websocket_payload
                    }
                )

        # 3. Cập nhật trạng thái thành công
        item.status = 'SENT'
        item.sent_at = timezone.now()
        item.error_message = None
        item.save(update_fields=['status', 'sent_at', 'error_message'])
        return True

    except Exception as e:
        try:
            item = NotificationQueue.objects.get(id=item_id)
            item.status = 'FAILED'
            item.error_message = str(e)
            item.save(update_fields=['status', 'error_message'])
        except Exception:
            pass
        return False


def enqueue_notification(
    recipient_user,
    recipient_email,
    subject,
    message,
    notification_type='GENERAL',
    action_url=None,
    websocket_target_group=None,
    websocket_payload=None,
    sync=False
):
    """
    Lưu thông báo vào bảng hàng đợi `NotificationQueue` và kích hoạt worker xử lý.
    """
    email_to = (recipient_email or (recipient_user.email if recipient_user else '') or '').strip()

    item = NotificationQueue.objects.create(
        recipient=recipient_user,
        recipient_email=email_to,
        subject=subject,
        message=message,
        action_url=action_url,
        notification_type=notification_type,
        status='PENDING'
    )

    if sync or getattr(settings, 'CELERY_TASK_ALWAYS_EAGER', False):
        _process_queue_item(item.id, websocket_target_group, websocket_payload)
    else:
        worker_thread = threading.Thread(
            target=_process_queue_item,
            args=(item.id, websocket_target_group, websocket_payload),
            daemon=True
        )
        worker_thread.start()

    return item


def push_websocket_group(group_name, payload):
    """Helper gửi trực tiếp gói tin WebSocket tới một group."""
    channel_layer = get_channel_layer()
    if channel_layer:
        try:
            async_to_sync(channel_layer.group_send)(
                group_name,
                {
                    'type': 'broadcast_notification',
                    'data': payload
                }
            )
        except Exception:
            pass


def notify_booking_created(booking, is_conflicted=False):
    """
    Khi người dùng gửi yêu cầu đặt phòng họp:
    1. Gửi email xác nhận cho người đăng ký
    2. Gửi email + WebSocket cho Admin để xét duyệt
    """
    hall_name = booking.hall.name
    creator_name = booking.user.fullname
    time_range = f"{booking.start_at:%H:%M %d/%m/%Y} - {booking.end_at:%H:%M %d/%m/%Y}"

    user_subject = f"Đã tiếp nhận đăng ký phòng họp #{booking.id}: {booking.title}"
    user_message = (
        f"Xin chào {creator_name},\n\n"
        f"Yêu cầu đăng ký phòng họp của bạn đã được hệ thống ghi nhận và đang chờ Admin phê duyệt:\n"
        f"- Mã cuộc họp: #{booking.id}\n"
        f"- Chủ đề: {booking.title}\n"
        f"- Phòng họp: {hall_name}\n"
        f"- Khung giờ: {time_range}\n"
        f"- Trạng thái: Chưa Duyệt (Sau khi Admin duyệt, bạn sẽ được mở quyền Thêm thành viên & Điều khiển IoT)\n"
    )
    if is_conflicted:
        user_message += "\n[CẢNH BÁO]: Khung giờ này đang trùng với một yêu cầu khác cùng phòng.\n"

    if booking.user.email:
        enqueue_notification(
            recipient_user=booking.user,
            recipient_email=booking.user.email,
            subject=user_subject,
            message=user_message,
            notification_type='CONFLICT_ALERT' if is_conflicted else 'BOOKING_CREATED',
            action_url='/dashboard/'
        )

    from apps.accounts.models import Account
    admins = Account.objects.filter(role='Admin').exclude(id=booking.user.id)

    admin_subject = f"[Cần duyệt] Đăng ký phòng họp #{booking.id}: {booking.title}"
    admin_message = (
        f"Ban Quản Trị thân mến,\n\n"
        f"Có yêu cầu đăng ký phòng họp mới cần phê duyệt:\n"
        f"- Người đăng ký (Chủ trì): {creator_name}\n"
        f"- Phòng họp: {hall_name}\n"
        f"- Khung giờ: {time_range}\n"
        f"- Xung đột lịch: {'CÓ TRÙNG LỊCH' if is_conflicted else 'Hợp lệ'}\n\n"
        f"Truy cập duyệt đơn tại: {_full_url('/admin/bookings/')}\n"
    )

    ws_payload = {
        'type': 'NEW_BOOKING',
        'booking_id': booking.id,
        'title': booking.title,
        'hall': hall_name,
        'user': creator_name,
        'time': time_range,
        'conflict': is_conflicted,
        'action_url': '/admin/bookings/',
        'message': f"Đơn đặt phòng mới #{booking.id} từ {creator_name} ({hall_name})"
    }

    admins = list(Account.objects.filter(role='Admin', is_active=True).exclude(id=booking.user.id))
    if not admins:
        enqueue_notification(
            recipient_user=None,
            recipient_email='',
            subject=admin_subject,
            message=admin_message,
            notification_type='BOOKING_CREATED',
            action_url='/admin/bookings/',
            websocket_target_group='admin_notifications',
            websocket_payload=ws_payload
        )
        return

    for idx, admin_user in enumerate(admins):
        enqueue_notification(
            recipient_user=admin_user,
            recipient_email=admin_user.email or '',
            subject=admin_subject,
            message=admin_message,
            notification_type='BOOKING_CREATED',
            action_url='/admin/bookings/',
            websocket_target_group='admin_notifications' if idx == 0 else None,
            websocket_payload=ws_payload if idx == 0 else None,
        )


def notify_booking_status_updated(booking, old_status, new_status):
    """
    Khi Admin duyệt / từ chối:
    - Nếu 'Duyệt': Gửi Email + WebSocket báo cho Người chủ trì (Host) biết đã được cấp quyền
      Thêm thành viên vào phòng họp và Quản lý thiết bị IoT theo khung giờ đã chọn!
    """
    creator_name = booking.user.fullname
    hall_name = booking.hall.name
    time_range = f"{booking.start_at:%H:%M %d/%m/%Y} - {booking.end_at:%H:%M %d/%m/%Y}"
    manage_url = f"/bookings/{booking.id}/manage/"

    type_mapping = {
        'Duyệt': 'BOOKING_APPROVED',
        'Từ Chối': 'BOOKING_REJECTED',
    }
    notification_type = type_mapping.get(new_status, 'GENERAL')

    subject = f"Kết quả phê duyệt phòng họp #{booking.id}: [{new_status}] {booking.title}"
    if new_status == 'Duyệt':
        message = (
            f"Xin chào Chủ trì {creator_name},\n\n"
            f"Chúc mừng! Đơn đăng ký phòng họp #{booking.id} ({booking.title}) của bạn ĐÃ ĐƯỢC ADMIN PHÊ DUYỆT.\n\n"
            f"- Phòng họp: {hall_name}\n"
            f"- Khung giờ được cấp quyền: {time_range}\n\n"
            f"Bây giờ bạn đã có toàn quyền của Người Chủ Trì (Host):\n"
            f"1. Thêm thành viên tham gia và gửi lời mời xác nhận (Accept/Decline)\n"
            f"2. Xem thời gian điểm danh vào/ra và danh sách người đi trễ\n"
            f"3. Nhận ảnh cảnh báo an ninh nếu có người không có quyền quét mặt tại cửa\n"
            f"4. Điều khiển đèn PWM, quạt DC PWM trên Dashboard IoT trong khung giờ họp\n\n"
            f"Truy cập trang Quản lý cuộc họp ngay tại: {_full_url(manage_url)}\n"
        )
    else:
        message = (
            f"Xin chào {creator_name},\n\n"
            f"Đơn đăng ký phòng họp #{booking.id} ({booking.title}) tại {hall_name} ({time_range}) "
            f"đã được chuyển sang trạng thái: [{new_status}].\n"
        )

    ws_payload = {
        'type': 'STATUS_UPDATED',
        'booking_id': booking.id,
        'title': booking.title,
        'hall': hall_name,
        'status': new_status,
        'action_url': manage_url if new_status == 'Duyệt' else '/dashboard/',
        'message': f"Cuộc họp #{booking.id} ({booking.title}) đã được chuyển trạng thái: {new_status}"
    }

    user_group = f"user_{booking.user.id}"
    enqueue_notification(
        recipient_user=booking.user,
        recipient_email=booking.user.email or '',
        subject=subject,
        message=message,
        notification_type=notification_type,
        action_url=manage_url if new_status == 'Duyệt' else '/dashboard/',
        websocket_target_group=user_group,
        websocket_payload=ws_payload
    )


def notify_meeting_invitation(participant, base_url=None):
    """
    Khi Người chủ trì thêm thành viên vào cuộc họp:
    Gửi thông báo qua WebSocket (kèm nút click vào link cuộc họp) VÀ gửi Email
    để thành viên bấm Accept (Đồng ý) hoặc Decline (Từ chối).
    """
    booking = participant.booking
    invitee = participant.user
    host_name = booking.user.fullname
    hall_name = booking.hall.name
    time_range = f"{booking.start_at:%H:%M %d/%m/%Y} - {booking.end_at:%H:%M %d/%m/%Y}"
    invite_url = f"/bookings/invite/{participant.invite_token}/"
    full_invite_url = _full_url(invite_url, base_url=base_url)

    subject = f"Lời mời tham gia cuộc họp: {booking.title} ({hall_name})"
    message = (
        f"Xin chào {invitee.fullname},\n\n"
        f"Bạn vừa được Chủ trì {host_name} thêm vào cuộc họp:\n"
        f"- Chủ đề: {booking.title}\n"
        f"- Phòng họp: {hall_name}\n"
        f"- Thời gian: {time_range}\n"
        f"- Nội dung: {booking.content or 'Trao đổi công việc'}\n\n"
        f"[QUAN TRỌNG]: Vui lòng nhấn vào đường link dưới đây để xác thực tài khoản và bấm 'Đồng ý tham gia (Accept)' "
        f"nhằm kích hoạt quyền nhận diện khuôn mặt mở cửa tự động:\n"
        f"👉 Link xác nhận tham gia: {full_invite_url}\n\n"
        f"Trân trọng,\nSpaceBook Smart Meeting Room"
    )

    ws_payload = {
        'type': 'MEETING_INVITE',
        'booking_id': booking.id,
        'title': booking.title,
        'hall': hall_name,
        'host': host_name,
        'time': time_range,
        'invite_token': participant.invite_token,
        'invite_url': invite_url,
        'action_url': invite_url,
        'message': f"{host_name} mời bạn tham gia cuộc họp '{booking.title}' tại {hall_name} ({time_range}). Nhấn để xác nhận Accept/Decline!"
    }

    user_group = f"user_{invitee.id}"
    enqueue_notification(
        recipient_user=invitee,
        recipient_email=invitee.email or '',
        subject=subject,
        message=message,
        notification_type='MEETING_INVITE',
        action_url=full_invite_url,
        websocket_target_group=user_group,
        websocket_payload=ws_payload
    )


def notify_invite_responded(participant):
    """
    Khi người được mời bấm Accept hoặc Decline -> Báo realtime qua WebSocket cho Người chủ trì.
    """
    booking = participant.booking
    host = booking.user
    responder = participant.user
    status_vi = "ĐỒNG Ý THAM GIA (Accepted)" if participant.invite_status == 'ACCEPTED' else "TỪ CHỐI (Declined)"
    manage_url = f"/bookings/{booking.id}/manage/"

    subject = f"Phản hồi lời mời họp #{booking.id}: {responder.fullname} đã {status_vi}"
    message = (
        f"Xin chào Chủ trì {host.fullname},\n\n"
        f"Thành viên {responder.fullname} (@{responder.username}) vừa phản hồi lời mời cuộc họp '{booking.title}':\n"
        f"- Trạng thái: {status_vi}\n"
    )
    if participant.decline_reason:
        message += f"- Lý do: {participant.decline_reason}\n"

    ws_payload = {
        'type': 'INVITE_RESPONSE',
        'booking_id': booking.id,
        'title': booking.title,
        'user_fullname': responder.fullname,
        'invite_status': participant.invite_status,
        'status_label': status_vi,
        'action_url': manage_url,
        'message': f"{responder.fullname} đã {status_vi} cuộc họp '{booking.title}'."
    }

    enqueue_notification(
        recipient_user=host,
        recipient_email=host.email or '',
        subject=subject,
        message=message,
        notification_type='INVITE_RESPONSE',
        action_url=manage_url,
        websocket_target_group=f"user_{host.id}",
        websocket_payload=ws_payload
    )


def notify_stranger_alert(access_event):
    """
    Khi Camera ở cửa phát hiện NGƯỜI LẠ (hoặc người không có quyền vào phòng):
    Gửi thông báo cảnh báo an ninh qua WebSocket kèm Ảnh chụp cho Người chủ trì (Host) / Admin.
    (Giao thức v2.0: KHÔNG có nút mở cửa từ xa).
    """
    hall = access_event.hall
    booking = access_event.booking
    host = booking.user if booking else None

    snapshot_url = getattr(access_event, 'snapshot_url', None) or (access_event.snapshot.url if access_event.snapshot else '')
    reason_label = dict(access_event.RESULT_CHOICES).get(access_event.result, access_event.result)
    person_name = access_event.matched_user.fullname if access_event.matched_user else "Người lạ (Không có trong DB)"

    ws_payload = {
        'type': 'STRANGER_ALERT',
        'event_id': access_event.id,
        'hall_id': hall.id,
        'hall_name': hall.name,
        'booking_id': booking.id if booking else None,
        'booking_title': booking.title if booking else 'Ngoài giờ họp',
        'person_name': person_name,
        'result': access_event.result,
        'reason': reason_label,
        'similarity': round(access_event.similarity or 0.0, 3),
        'snapshot_url': snapshot_url,
        'timestamp': timezone.localtime(access_event.created_at).strftime('%H:%M:%S %d/%m/%Y'),
        'message': f"CẢNH BÁO CỬA PHÒNG {hall.name}: Phát hiện '{person_name}' ({reason_label})!"
    }

    if host:
        subject = f"[Cảnh báo An ninh] Phát hiện {person_name} tại cửa phòng {hall.name}"
        message = (
            f"Xin chào Chủ trì {host.fullname},\n\n"
            f"Hệ thống Camera nhận diện tại cửa phòng '{hall.name}' (Cuộc họp: {booking.title}) "
            f"vừa phát hiện một người không đủ quyền vào phòng (cửa giữ khóa):\n"
            f"- Đối tượng: {person_name}\n"
            f"- Kết quả: {reason_label}\n"
            f"- Thời gian: {ws_payload['timestamp']}\n\n"
            f"Bạn có thể xem lại ảnh chụp trên trang Quản lý cuộc họp.\n"
        )
        enqueue_notification(
            recipient_user=host,
            recipient_email=host.email or '',
            subject=subject,
            message=message,
            notification_type='STRANGER_ALERT',
            action_url=f"/bookings/{booking.id}/manage/",
            websocket_target_group=f"user_{host.id}",
            websocket_payload=ws_payload
        )
    else:
        push_websocket_group('admin_notifications', ws_payload)


def _recompute_batch_counts(batch_data):
    items = batch_data.get('items', [])
    total = len(items)
    sent = sum(1 for x in items if x.get('status') == 'SENT')
    failed = sum(1 for x in items if x.get('status') == 'FAILED')
    processing = sum(1 for x in items if x.get('status') == 'PROCESSING')
    processed = sent + failed
    pending = max(0, total - processed - processing)
    percent = int(round((processed / total) * 100)) if total > 0 else 100

    batch_data['total'] = total
    batch_data['sent'] = sent
    batch_data['failed'] = failed
    batch_data['processing'] = processing
    batch_data['processed'] = processed
    batch_data['pending'] = pending
    batch_data['percent'] = percent
    return batch_data


def run_notification_batch(batch_id):
    """
    Thực thi gửi mail cho toàn bộ người nhận trong lô `batch_id`,
    cập nhật trực tiếp trạng thái từng bước lên Redis và phát sự kiện WebSocket.
    """
    batch_data = get_batch_progress(batch_id)
    if not batch_data:
        return None

    if batch_data.get('status') in ('COMPLETED', 'COMPLETED_WITH_ERRORS'):
        return batch_data

    batch_data['status'] = 'PROCESSING'
    _recompute_batch_counts(batch_data)
    save_batch_progress(batch_data)
    push_websocket_group('admin_notifications', {
        'type': 'BATCH_PROGRESS',
        'batch': batch_data,
    })

    smtp_conn = None
    try:
        smtp_conn = get_connection(fail_silently=False)
        smtp_conn.open()
    except Exception:
        smtp_conn = None

    try:
        for entry in batch_data.get('items', []):
            if entry.get('status') in ('SENT', 'FAILED'):
                continue

            queue_id = entry.get('queue_id')
            user_id = entry.get('user_id')
            entry['status'] = 'PROCESSING'
            batch_data['current_recipient'] = f"{entry.get('fullname')} ({entry.get('email')})"
            _recompute_batch_counts(batch_data)
            save_batch_progress(batch_data)
            push_websocket_group('admin_notifications', {
                'type': 'BATCH_PROGRESS',
                'batch': batch_data,
            })

            ws_user_payload = {
                'type': 'GENERAL_NOTIFICATION',
                'subject': batch_data.get('subject', 'Thông báo mới'),
                'message': batch_data.get('message_preview', ''),
                'sender': batch_data.get('created_by', 'Ban Quản Trị'),
            }

            ok = _process_queue_item(
                queue_id,
                websocket_target_group=f"user_{user_id}" if user_id else None,
                websocket_payload=ws_user_payload if user_id else None,
                connection=smtp_conn,
            )

            if not ok and smtp_conn is not None:
                # Nếu kết nối SMTP gặp sự cố giữa chừng, đóng và thử mở lại cho người kế tiếp
                try:
                    smtp_conn.close()
                except Exception:
                    pass
                try:
                    smtp_conn = get_connection(fail_silently=False)
                    smtp_conn.open()
                except Exception:
                    smtp_conn = None

            q_item = NotificationQueue.objects.filter(id=queue_id).only(
                'id', 'status', 'error_message', 'sent_at'
            ).first()
            if q_item:
                entry['status'] = q_item.status
                entry['error'] = q_item.error_message
                entry['sent_at'] = (
                    timezone.localtime(q_item.sent_at).strftime('%H:%M:%S')
                    if q_item.sent_at else None
                )
            else:
                entry['status'] = 'SENT' if ok else 'FAILED'

            _recompute_batch_counts(batch_data)
            save_batch_progress(batch_data)
            push_websocket_group('admin_notifications', {
                'type': 'BATCH_PROGRESS',
                'batch': batch_data,
            })
    finally:
        if smtp_conn is not None:
            try:
                smtp_conn.close()
            except Exception:
                pass

    batch_data['current_recipient'] = None
    batch_data['finished_at'] = timezone.localtime(timezone.now()).strftime('%H:%M:%S %d/%m/%Y')
    _recompute_batch_counts(batch_data)
    batch_data['percent'] = 100
    batch_data['status'] = 'COMPLETED' if batch_data.get('failed', 0) == 0 else 'COMPLETED_WITH_ERRORS'
    save_batch_progress(batch_data)
    push_websocket_group('admin_notifications', {
        'type': 'BATCH_PROGRESS',
        'batch': batch_data,
    })
    return batch_data


def enqueue_broadcast_batch(sender_user, recipients, subject, message):
    """
    Khởi tạo lô gửi thông báo email cho nhiều người dùng:
    1. Tạo bản ghi `NotificationQueue` cho từng người nhận
    2. Ghi cấu trúc theo dõi tiến trình vào Redis (`notif_batch:<id>`)
    3. Đẩy tác vụ sang Celery (qua Redis Broker) hoặc Thread dự phòng
    """
    batch_id = uuid.uuid4().hex[:10]
    now_local = timezone.localtime(timezone.now())
    sender_name = getattr(sender_user, 'fullname', '') or getattr(sender_user, 'username', 'Admin')

    created_items = []
    batch_entries = []

    for recipient in recipients:
        email_addr = (recipient.email or '').strip()
        personalized_msg = (
            f"Xin chào {recipient.fullname},\n\n"
            f"{message.strip()}\n\n"
            f"---\n"
            f"Trân trọng,\n"
            f"{sender_name} - Ban Quản Trị SpaceBook IoT"
        )
        q_item = NotificationQueue.objects.create(
            recipient=recipient,
            recipient_email=email_addr,
            subject=subject.strip(),
            message=personalized_msg,
            notification_type='GENERAL',
            status='PENDING',
        )
        created_items.append(q_item)
        batch_entries.append({
            'queue_id': q_item.id,
            'user_id': recipient.id,
            'fullname': recipient.fullname,
            'username': recipient.username,
            'email': email_addr,
            'status': 'PENDING',
            'error': None,
            'sent_at': None,
        })

    preview = message.strip()
    if len(preview) > 120:
        preview = preview[:117] + '...'

    batch_data = {
        'batch_id': batch_id,
        'subject': subject.strip(),
        'message_preview': preview,
        'created_by': sender_name,
        'created_at': now_local.strftime('%H:%M:%S %d/%m/%Y'),
        'finished_at': None,
        'status': 'QUEUED',
        'total': len(batch_entries),
        'processed': 0,
        'sent': 0,
        'failed': 0,
        'processing': 0,
        'pending': len(batch_entries),
        'percent': 0,
        'current_recipient': None,
        'items': batch_entries,
    }

    save_batch_progress(batch_data)

    recent_ids = cache.get(RECENT_BATCHES_KEY) or []
    recent_ids = [batch_id] + [bid for bid in recent_ids if bid != batch_id]
    cache.set(RECENT_BATCHES_KEY, recent_ids[:10], timeout=BATCH_REDIS_TTL)

    push_websocket_group('admin_notifications', {
        'type': 'BATCH_PROGRESS',
        'batch': batch_data,
    })

    dispatched = False
    if getattr(settings, 'USE_REDIS', False) and not getattr(settings, 'CELERY_TASK_ALWAYS_EAGER', False):
        try:
            from .tasks import process_notification_batch_task
            process_notification_batch_task.delay(batch_id)
            dispatched = True
        except Exception:
            dispatched = False

    if not dispatched:
        if getattr(settings, 'CELERY_TASK_ALWAYS_EAGER', False):
            run_notification_batch(batch_id)
        else:
            worker_thread = threading.Thread(
                target=run_notification_batch,
                args=(batch_id,),
                daemon=True,
            )
            worker_thread.start()

    return batch_data, created_items
