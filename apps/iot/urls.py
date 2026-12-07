from django.urls import path
from . import views

urlpatterns = [
    # Trang chi tiết Phòng họp & Điều khiển IoT (Đèn PWM + Quạt DC PWM + Cảm biến Nhiệt độ/Độ ẩm/Báo cháy)
    path('halls/<int:hall_id>/', views.iot_hall_detail, name='hall_detail'),
    path('iot/halls/<int:hall_id>/', views.iot_hall_detail, name='iot_hall_detail'),
    path('iot/halls/<int:hall_id>/control/', views.iot_device_control, name='iot_device_control'),
    path('iot/dashboard/', views.iot_dashboard_overview, name='iot_dashboard'),

    # API đồng bộ trạng thái thiết bị IoT thời gian thực lên bảng Web
    path('api/iot/halls/<int:hall_id>/live-state/', views.api_hall_live_state, name='api_hall_live_state'),
    path('api/iot/live-overview/', views.api_iot_live_overview, name='api_iot_live_overview'),

    # Admin: Quản lý Thiết bị - Nhánh 2 (Thiết bị IoT)
    path('admin/iot-devices/', views.admin_iot_devices_list, name='admin_iot_devices_list'),
    path('admin/iot-devices/create/', views.admin_iot_device_create, name='admin_iot_device_create'),
    path('admin/iot-devices/<int:device_id>/edit/', views.admin_iot_device_edit, name='admin_iot_device_edit'),
    path('admin/iot-devices/<int:device_id>/delete/', views.admin_iot_device_delete, name='admin_iot_device_delete'),

    # Báo cáo thống kê
    path('reports/', views.reports_dashboard_view, name='reports_dashboard'),
    path('reports/export/', views.reports_export_excel, name='reports_export_excel'),

    # =========================================================================
    # GIAO THỨC v2.0 - HTTPS API CHO RASPBERRY PI
    # =========================================================================
    path('api/v1/recognitions', views.api_v1_recognitions, name='api_v1_recognitions'),
    path('api/v1/recognitions/', views.api_v1_recognitions, name='api_v1_recognitions_slash'),

    # Endpoints phần cứng / cấu hình Node
    path('api/iot/face/verify/', views.api_v1_recognitions, name='api_face_verify'),
    path('api/iot/node/config/', views.api_node_config, name='api_node_config'),
    path('api/iot/door-exit/', views.api_door_exit, name='api_door_exit'),
    path('api/iot/telemetry/', views.api_telemetry_push, name='api_telemetry_push'),
]
