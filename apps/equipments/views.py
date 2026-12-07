from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from apps.accounts.decorators import admin_required
from .models import Equipment
from .forms import EquipmentForm
from .services import import_equipments_from_file

@admin_required
def admin_equipments_list(request):
    from django.core.paginator import Paginator
    equipments = Equipment.objects.select_related('hall').all().order_by('id')
    paginator = Paginator(equipments, 8)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    return render(request, 'admin/equipments/index.html', {
        'equipments': page_obj,
        'page_obj': page_obj,
    })


@admin_required
def admin_equipment_create(request):
    if request.method == 'POST':
        form = EquipmentForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, 'Thêm mới trang thiết bị thành công!')
            return redirect('admin_equipments_list')
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f'{error}')
    else:
        form = EquipmentForm()

    return render(request, 'admin/equipments/form.html', {
        'form': form,
        'is_edit': False
    })


@admin_required
def admin_equipment_edit(request, equipment_id):
    equipment = get_object_or_404(Equipment, id=equipment_id)
    if request.method == 'POST':
        form = EquipmentForm(request.POST, instance=equipment)
        if form.is_valid():
            form.save()
            messages.success(request, f'Cập nhật thiết bị "{equipment.name}" thành công!')
            return redirect('admin_equipments_list')
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f'{error}')
    else:
        form = EquipmentForm(instance=equipment)

    return render(request, 'admin/equipments/form.html', {
        'form': form,
        'equipment': equipment,
        'is_edit': True
    })


@admin_required
def admin_equipment_delete(request, equipment_id):
    equipment = get_object_or_404(Equipment, id=equipment_id)
    name = equipment.name
    equipment.delete()
    messages.success(request, f'Xóa thiết bị "{name}" thành công!')
    return redirect('admin_equipments_list')


@admin_required
def admin_equipment_import_excel(request):
    if request.method == 'POST':
        excel_file = request.FILES.get('excel_file')
        if not excel_file:
            messages.error(request, 'Vui lòng chọn file để tải lên (.xlsx, .xls, .csv).')
            return redirect('admin_equipments_list')

        # Check file size (max 2MB)
        if excel_file.size > 2 * 1024 * 1024:
            messages.error(request, 'File tải lên không được vượt quá 2MB.')
            return redirect('admin_equipments_list')

        try:
            count = import_equipments_from_file(excel_file)
            messages.success(request, f'Nhập thành công {count} thiết bị từ file!')
        except Exception as e:
            messages.error(request, f'Lỗi khi nhập file Excel: {str(e)}')

    return redirect('admin_equipments_list')
