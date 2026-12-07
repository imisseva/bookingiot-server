import os
from django.conf import settings
from django.core.cache import cache


def _pending_invites_cache_key(user_id):
    return f"pending_invites_count_u_{user_id}"


def invalidate_pending_invites_cache(user_id):
    if not user_id:
        return
    try:
        cache.delete(_pending_invites_cache_key(user_id))
    except Exception:
        pass


def iot_endpoints_context(request):
    """
    Cung cấp thông tin cổng kết nối sang container API & WebSocket riêng biệt (mặc định cổng 8001 khi chạy Docker).
    Nếu chạy local 1 tiến trình (SPLIT_SERVICES=False) thì dùng chung cổng hiện tại.
    """
    split_services = getattr(settings, 'SPLIT_SERVICES', False)
    api_ws_port = getattr(settings, 'API_WS_PORT', '8001')

    host_only = request.get_host().split(':')[0]
    scheme = 'https' if request.is_secure() else 'http'
    ws_scheme = 'wss' if request.is_secure() else 'ws'

    if split_services:
        api_base_url = f"{scheme}://{host_only}:{api_ws_port}"
        ws_base_url = f"{ws_scheme}://{host_only}:{api_ws_port}"
    else:
        api_base_url = ""
        ws_base_url = f"{ws_scheme}://{request.get_host()}"

    pending_invitations_count = 0
    if hasattr(request, 'user') and request.user.is_authenticated and request.user.role == 'User':
        cache_key = _pending_invites_cache_key(request.user.id)
        try:
            cached_val = cache.get(cache_key)
        except Exception:
            cached_val = None

        if cached_val is not None:
            pending_invitations_count = cached_val
        else:
            try:
                from apps.bookings.models import MeetingParticipant
                pending_invitations_count = MeetingParticipant.objects.filter(
                    user=request.user,
                    invite_status='PENDING'
                ).exclude(role='HOST').count()
                try:
                    cache.set(cache_key, pending_invitations_count, 30)
                except Exception:
                    pass
            except Exception:
                pass

    return {
        'SPLIT_SERVICES': split_services,
        'API_WS_PORT': api_ws_port,
        'API_BASE_URL': api_base_url,
        'WS_BASE_URL': ws_base_url,
        'pending_invitations_count': pending_invitations_count,
    }
