from django.urls import path
from . import views

urlpatterns = [
    path('admin/equipments/', views.admin_equipments_list, name='admin_equipments_list'),
    path('admin/equipments/create/', views.admin_equipment_create, name='admin_equipment_create'),
    path('admin/equipments/<int:equipment_id>/edit/', views.admin_equipment_edit, name='admin_equipment_edit'),
    path('admin/equipments/<int:equipment_id>/delete/', views.admin_equipment_delete, name='admin_equipment_delete'),
    path('admin/equipments/import/', views.admin_equipment_import_excel, name='admin_equipment_import_excel'),
]
