from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from apps.accounts.decorators import admin_required
from .models import Hall
from .forms import HallForm


@login_required
def halls_list_view(request):
    if request.user.role == 'Admin':
        return redirect('admin_halls_list')

    from datetime import timedelta
    from django.utils import timezone
    from apps.bookings.models import Booking

    halls = list(Hall.objects.prefetch_related('equipments', 'iot_devices').select_related('node').all().order_by('name'))
    now = timezone.now()
    user_active_bookings = {}
    for b in (
        Booking.objects.filter(
            user=request.user,
            status='Duyệt',
            start_at__lte=now + timedelta(minutes=15),
            end_at__gte=now,
        )
        .order_by('start_at')
    ):
        if b.hall_id not in user_active_bookings:
            user_active_bookings[b.hall_id] = b

    for h in halls:
        active_booking = user_active_bookings.get(h.id)
        h.user_can_control_now = active_booking is not None
        h.active_host_booking = active_booking

    total_halls = len(halls)
    ready_halls = sum(1 for h in halls if h.status == 'Được sử dụng')
    maintenance_halls = sum(1 for h in halls if h.status == 'Đang bảo trì')
    total_capacity = sum(h.capacity for h in halls)

    return render(request, 'halls/index.html', {
        'halls': halls,
        'total_halls': total_halls,
        'ready_halls': ready_halls,
        'maintenance_halls': maintenance_halls,
        'total_capacity': total_capacity,
    })


@admin_required
def admin_halls_list(request):
    halls = Hall.objects.select_related('node').all().order_by('id')
    return render(request, 'admin/halls/index.html', {'halls': halls})


@admin_required
def admin_hall_create(request):
    if request.method == 'POST':
        form = HallForm(request.POST, request.FILES)
        if form.is_valid():
            if 'image' in request.FILES:
                form.instance.image_url = None
            hall = form.save()
            messages.success(request, 'Thêm mới hội trường thành công!')
            return redirect('admin_halls_list')
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f'{error}')
    else:
        form = HallForm()

    return render(request, 'admin/halls/form.html', {
        'form': form,
        'is_edit': False
    })


@admin_required
def admin_hall_edit(request, hall_id):
    hall = get_object_or_404(Hall, id=hall_id)
    if request.method == 'POST':
        form = HallForm(request.POST, request.FILES, instance=hall)
        if form.is_valid():
            if 'image' in request.FILES:
                form.instance.image_url = None
            hall = form.save()
            messages.success(request, f'Cập nhật hội trường "{hall.name}" thành công!')
            return redirect('admin_halls_list')
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f'{error}')
    else:
        form = HallForm(instance=hall)

    return render(request, 'admin/halls/form.html', {
        'form': form,
        'hall': hall,
        'is_edit': True
    })


@admin_required
def admin_hall_delete(request, hall_id):
    hall = get_object_or_404(Hall, id=hall_id)
    if hall.bookings.exists():
        messages.error(request, 'Không thể xóa hội trường này vì đang có lịch đặt liên quan.')
        return redirect('admin_halls_list')

    hall_name = hall.name
    hall.delete()
    messages.success(request, f'Xóa hội trường "{hall_name}" thành công!')
    return redirect('admin_halls_list')
