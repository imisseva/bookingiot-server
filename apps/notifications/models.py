from django.db import models
from django.conf import settings


class NotificationQueue(models.Model):
    STATUS_CHOICES = (
        ('PENDING', 'Chờ xử lý trong hàng đợi'),
        ('PROCESSING', 'Đang xử lý'),
        ('SENT', 'Đã gửi thành công'),
        ('FAILED', 'Thất bại'),
    )

    TYPE_CHOICES = (
        ('BOOKING_CREATED', 'Đơn đặt phòng mới'),
        ('BOOKING_APPROVED', 'Đã duyệt đơn đặt phòng'),
        ('BOOKING_REJECTED', 'Đã từ chối đơn đặt phòng'),
        ('BOOKING_RESERVED', 'Đơn đặt phòng xếp dự bị'),
        ('MEETING_INVITE', 'Lời mời tham gia cuộc họp'),
        ('INVITE_RESPONSE', 'Phản hồi lời mời họp (Accept/Decline)'),
        ('STRANGER_ALERT', 'Cảnh báo người lạ tại cửa phòng họp'),
        ('CONFLICT_ALERT', 'Cảnh báo trùng lịch'),
        ('GENERAL', 'Thông báo chung'),
    )

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notifications",
        verbose_name="Người nhận"
    )
    recipient_email = models.CharField(max_length=100, blank=True, default='', verbose_name="Email nhận")
    subject = models.CharField(max_length=255, verbose_name="Tiêu đề thông báo")
    message = models.TextField(verbose_name="Nội dung thông báo")
    action_url = models.CharField(max_length=255, blank=True, null=True, verbose_name="Đường dẫn hành động (Link)")
    is_read = models.BooleanField(default=False, verbose_name="Đã đọc")
    notification_type = models.CharField(max_length=50, choices=TYPE_CHOICES, default='GENERAL', verbose_name="Loại thông báo")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING', verbose_name="Trạng thái hàng đợi")
    error_message = models.TextField(null=True, blank=True, verbose_name="Chi tiết lỗi (nếu có)")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Thời điểm vào hàng đợi")
    sent_at = models.DateTimeField(null=True, blank=True, verbose_name="Thời điểm gửi")

    class Meta:
        db_table = "NotificationQueue"
        ordering = ['-created_at']
        verbose_name = "Hàng đợi thông báo"
        verbose_name_plural = "Hàng đợi thông báo"

    def __str__(self):
        return f"[{self.status}] {self.subject} -> {self.recipient_email}"
