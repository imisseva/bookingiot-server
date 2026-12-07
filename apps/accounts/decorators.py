from functools import wraps
from django.shortcuts import redirect
from django.contrib import messages

def admin_required(view_func):
    @wraps(view_func)
    def _wrapped_view(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('login')
        if request.user.role != 'Admin':
            messages.error(request, 'Bạn không có quyền truy cập khu vực này.')
            return redirect('dashboard')
        return view_func(request, *args, **kwargs)
    return _wrapped_view
