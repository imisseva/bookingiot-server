from django.urls import path
from . import views

urlpatterns = [
    path('admin/notifications/', views.admin_notification_queue_list, name='admin_notifications_queue'),
    path('admin/notifications/broadcast/', views.admin_broadcast_notification, name='admin_notification_broadcast'),
    path('admin/notifications/batch-progress/', views.admin_batch_progress_api, name='admin_notification_batch_progress'),
    path('admin/notifications/<int:item_id>/retry/', views.admin_notification_retry, name='admin_notification_retry'),
    path('api/notifications/', views.user_notifications_api, name='user_notifications_api'),
    path('api/notifications/mark-read/', views.user_notifications_mark_read, name='user_notifications_mark_read'),
]
