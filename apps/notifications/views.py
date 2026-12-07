from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse
from django.contrib import messages
from django.db.models import Count, Q
from django.utils import timezone
from apps.accounts.decorators import admin_required
from apps.accounts.models import Account
from .models import NotificationQueue
from .services import (
    enqueue_notification,
    enqueue_broadcast_batch,
    get_batch_progress,
    get_recent_batches,
)


def _get_queue_stats():
    return NotificationQueue.objects.aggregate(
        total=Count('id'),
        sent=Count('id', filter=Q(status='SENT')),
        pending=Count('id', filter=Q(status__in=['PENDING', 'PROCESSING'])),
        failed=Count('id', filter=Q(status='FAILED')),
    )


def _serialize_queue_row(item):
    return {
        'id': item.id,
        'recipient_name': item.recipient.fullname if item.recipient else 'Hệ thống',
        'recipient_email': item.recipient_email or 'N/A',
        'subject': item.subject,
        'message_short': (item.message[:67] + '...') if len(item.message or '') > 70 else (item.message or ''),
        'type_display': item.get_notification_type_display(),
        'status': item.status,
        'error_message': item.error_message or '',
        'created_at': timezone.localtime(item.created_at).strftime('%H:%M %d/%m') if item.created_at else '',
        'sent_at': timezone.localtime(item.sent_at).strftime('%H:%M %d/%m') if item.sent_at else '',
    }


def _summarize_batches(batches):
    return [
        {
            'batch_id': b.get('batch_id'),
            'subject': b.get('subject'),
            'status': b.get('status'),
            'percent': b.get('percent', 0),
            'sent': b.get('sent', 0),
            'failed': b.get('failed', 0),
            'total': b.get('total', 0),
            'created_at': b.get('created_at', ''),
        }
        for b in batches
    ]


@admin_required
def admin_notification_queue_list(request):
    from django.core.paginator import Paginator
    status_filter = request.GET.get('status', '')
    items = NotificationQueue.objects.select_related('recipient').all()
    if status_filter:
        items = items.filter(status=status_filter)
    items = items.order_by('-created_at')

    paginator = Paginator(items, 8)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    query_params = request.GET.copy()
    if 'page' in query_params:
        del query_params['page']
    query_string = query_params.urlencode()

    stats = _get_queue_stats()

    recipient_users = list(
        Account.objects.filter(is_active=True)
        .exclude(role='Admin')
        .only('id', 'username', 'fullname', 'email', 'avatar_url', 'role')
        .order_by('fullname')
    )
    emailable_count = sum(1 for u in recipient_users if (u.email or '').strip())

    recent_batches = get_recent_batches(limit=5)
    active_batch = recent_batches[0] if recent_batches else None

    return render(request, 'admin/notifications/index.html', {
        'items': page_obj,
        'page_obj': page_obj,
        'query_string': query_string,
        'stats': stats,
        'current_status': status_filter,
        'status_choices': NotificationQueue.STATUS_CHOICES,
        'recipient_users': recipient_users,
        'emailable_count': emailable_count,
        'active_batch': active_batch,
        'recent_batches_summary': _summarize_batches(recent_batches),
    })


@admin_required
def admin_broadcast_notification(request):
    if request.method != 'POST':
        return redirect('admin_notifications_queue')

    is_ajax = request.headers.get('X-Requested-With') == 'XMLHttpRequest'
    subject = (request.POST.get('subject') or '').strip()
    message = (request.POST.get('message') or '').strip()
    send_all = (request.POST.get('send_all') or '').lower() in ('1', 'true', 'on')
    recipient_ids = request.POST.getlist('recipient_ids')

    if not subject or not message:
        err = 'Vui lòng nhập đầy đủ tiêu đề và nội dung thông báo.'
        if is_ajax:
            return JsonResponse({'ok': False, 'error': err}, status=400)
        messages.error(request, err)
        return redirect('admin_notifications_queue')

    qs = Account.objects.filter(is_active=True).exclude(role='Admin').exclude(email__isnull=True).exclude(email='')
    if not send_all:
        valid_ids = [int(uid) for uid in recipient_ids if str(uid).isdigit()]
        if not valid_ids:
            err = 'Vui lòng chọn ít nhất một người nhận hoặc bật tùy chọn Gửi tất cả.'
            if is_ajax:
                return JsonResponse({'ok': False, 'error': err}, status=400)
            messages.error(request, err)
            return redirect('admin_notifications_queue')
        qs = qs.filter(id__in=valid_ids)

    recipients = list(qs.order_by('fullname'))
    if not recipients:
        err = 'Không tìm thấy người dùng nào có địa chỉ email hợp lệ để gửi.'
        if is_ajax:
            return JsonResponse({'ok': False, 'error': err}, status=400)
        messages.error(request, err)
        return redirect('admin_notifications_queue')

    batch_data, created_items = enqueue_broadcast_batch(
        sender_user=request.user,
        recipients=recipients,
        subject=subject,
        message=message,
    )

    if is_ajax:
        recent_batches = get_recent_batches(limit=5)
        return JsonResponse({
            'ok': True,
            'message': f"Đã đưa {len(created_items)} email thông báo vào hàng đợi gửi!",
            'batch': batch_data,
            'recent_batches': _summarize_batches(recent_batches),
            'stats': _get_queue_stats(),
            'new_rows': [_serialize_queue_row(it) for it in reversed(created_items)],
        })

    messages.success(request, f"Đã đưa {len(created_items)} thông báo vào hàng đợi gửi email!")
    return redirect('admin_notifications_queue')


@admin_required
def admin_batch_progress_api(request):
    batch_id = (request.GET.get('batch_id') or '').strip()
    recent_batches = get_recent_batches(limit=5)
    if batch_id:
        batch = get_batch_progress(batch_id)
    else:
        batch = recent_batches[0] if recent_batches else None

    return JsonResponse({
        'ok': True,
        'batch': batch,
        'recent_batches': _summarize_batches(recent_batches),
        'stats': _get_queue_stats(),
    })


@admin_required
def admin_notification_retry(request, item_id):
    item = get_object_or_404(NotificationQueue, id=item_id)
    if request.method == 'POST':
        item.status = 'PENDING'
        item.error_message = None
        item.save(update_fields=['status', 'error_message'])

        from .services import _process_queue_item
        import threading
        t = threading.Thread(target=_process_queue_item, args=(item.id,), daemon=True)
        t.start()

        messages.success(request, f'Đã đưa thông báo #{item.id} vào hàng đợi gửi lại!')

    return redirect('admin_notifications_queue')


def user_notifications_api(request):
    if not request.user.is_authenticated:
        return JsonResponse({'unauthenticated': True}, status=401)
    notifications = NotificationQueue.objects.filter(recipient=request.user).order_by('-created_at')[:30]
    unread_count = NotificationQueue.objects.filter(recipient=request.user, is_read=False).count()
    return JsonResponse({
        'unread_count': unread_count,
        'notifications': [
            {
                'id': n.id,
                'subject': n.subject,
                'message': n.message,
                'action_url': n.action_url,
                'notification_type': n.notification_type,
                'is_read': n.is_read,
                'created_at': timezone.localtime(n.created_at).strftime('%H:%M %d/%m'),
            }
            for n in notifications
        ]
    })


def user_notifications_mark_read(request):
    if not request.user.is_authenticated:
        return JsonResponse({'unauthenticated': True}, status=401)

    item_id = request.POST.get('id') or request.GET.get('id')
    if not item_id and request.body:
        try:
            import json
            data = json.loads(request.body.decode('utf-8'))
            item_id = data.get('id')
        except Exception:
            pass

    if item_id:
        NotificationQueue.objects.filter(recipient=request.user, id=item_id, is_read=False).update(is_read=True)
    else:
        NotificationQueue.objects.filter(recipient=request.user, is_read=False).update(is_read=True)
    return JsonResponse({'ok': True})

