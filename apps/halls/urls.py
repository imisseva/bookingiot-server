from django.urls import path
from . import views

urlpatterns = [
    path('halls/', views.halls_list_view, name='halls_list'),
    path('admin/halls/', views.admin_halls_list, name='admin_halls_list'),
    path('admin/halls/create/', views.admin_hall_create, name='admin_hall_create'),
    path('admin/halls/<int:hall_id>/edit/', views.admin_hall_edit, name='admin_hall_edit'),
    path('admin/halls/<int:hall_id>/delete/', views.admin_hall_delete, name='admin_hall_delete'),
]
