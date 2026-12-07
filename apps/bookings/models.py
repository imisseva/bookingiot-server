import secrets
from datetime import timedelta
from django.db import models
from django.conf import settings
from django.utils import timezone
from apps.halls.models import Hall


class Booking(models.Model):
    STATUS_CHOICES = (
        ('Chưa Duyệt', 'Chưa Duyệt'),
        ('Duyệt', 'Duyệt'),
        ('Dự bị', 'Dự bị'),
        ('Từ Chối', 'Từ Chối'),
        ('Đã Hủy', 'Đã Hủy'),
    )

    title = models.CharField(max_length=150, verbose_name="Tiêu đề cuộc họp")
    content = models.TextField(blank=True, null=True, verbose_name="Nội dung cuộc họp")
    requirement = models.TextField(blank=True, null=True, verbose_name="Yêu cầu hỗ trợ")
    company = models.CharField(max_length=150, blank=True, null=True, verbose_name="Đơn vị tổ chức")
    attendee = models.PositiveIntegerField(default=1, verbose_name="Số người dự kiến")
    status = models.CharField(max_length=50, choices=STATUS_CHOICES, default='Chưa Duyệt', verbose_name="Trạng thái")

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="bookings",
        verbose_name="Người chủ trì (Host)"
    )
    hall = models.ForeignKey(
        Hall,
        on_delete=models.CASCADE,
        related_name="bookings",
        verbose_name="Phòng họp"
    )

    start_at = models.DateTimeField(verbose_name="Thời gian bắt đầu")
    end_at = models.DateTimeField(verbose_name="Thời gian kết thúc")
    late_grace_minutes = models.PositiveIntegerField(default=15, verbose_name="Số phút ân hạn đi trễ")
    conflict = models.BooleanField(default=False, verbose_name="Trùng lịch")

    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_bookings",
        verbose_name="Người duyệt"
    )
    approved_at = models.DateTimeField(null=True, blank=True, verbose_name="Thời điểm duyệt")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Thời gian tạo")

    class Meta:
        db_table = "Bookings"
        ordering = ['-start_at', '-created_at']
        verbose_name = "Cuộc họp / Đặt phòng"
        verbose_name_plural = "Cuộc họp / Đặt phòng"

    def __str__(self):
        return f"{self.title} - {self.hall.name} ({self.start_at:%d/%m/%Y %H:%M})"

    @property
    def is_approved(self):
        return self.status == 'Duyệt'

    @property
    def is_within_control_window(self):
        """
        Người chủ trì được điều khiển thiết bị IoT của phòng trong khung [start_at - 15 phút, end_at]
        khi cuộc họp đã được Duyệt.
        """
        if self.status != 'Duyệt':
            return False
        now = timezone.now()
        return (self.start_at - timedelta(minutes=15)) <= now <= self.end_at

    @property
    def duration_hours(self):
        if self.start_at and self.end_at and self.end_at > self.start_at:
            return round((self.end_at - self.start_at).total_seconds() / 3600.0, 2)
        return 0.0


def generate_invite_token():
    return secrets.token_urlsafe(24)


class MeetingParticipant(models.Model):
    ROLE_CHOICES = (
        ('HOST', 'Người chủ trì'),
        ('PARTICIPANT', 'Người tham gia'),
    )
    INVITE_STATUS_CHOICES = (
        ('PENDING', 'Chờ phản hồi'),
        ('ACCEPTED', 'Đã đồng ý (Accept)'),
        ('DECLINED', 'Từ chối (Decline)'),
    )

    booking = models.ForeignKey(
        Booking,
        on_delete=models.CASCADE,
        related_name="participants",
        verbose_name="Cuộc họp"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="meeting_participations",
        verbose_name="Thành viên"
    )
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='PARTICIPANT', verbose_name="Vai trò trong cuộc họp")
    invite_status = models.CharField(max_length=20, choices=INVITE_STATUS_CHOICES, default='PENDING', verbose_name="Trạng thái lời mời")
    invite_token = models.CharField(max_length=64, unique=True, default=generate_invite_token, verbose_name="Mã xác nhận lời mời")
    invited_at = models.DateTimeField(auto_now_add=True, verbose_name="Thời điểm mời")
    responded_at = models.DateTimeField(null=True, blank=True, verbose_name="Thời điểm phản hồi")
    decline_reason = models.CharField(max_length=255, blank=True, null=True, verbose_name="Lý do từ chối")

    class Meta:
        db_table = "MeetingParticipants"
        unique_together = ('booking', 'user')
        verbose_name = "Thành viên cuộc họp"
        verbose_name_plural = "Thành viên cuộc họp"

    def __str__(self):
        return f"{self.user.fullname} -> {self.booking.title} ({self.invite_status})"


class AttendanceLog(models.Model):
    CHECKOUT_SOURCE_CHOICES = (
        ('DOOR_EXIT', 'Cảm biến / Nút bấm cửa ra'),
        ('ROOM_EMPTY', 'Phòng trống'),
        ('MEETING_END', 'Kết thúc cuộc họp'),
        ('MANUAL', 'Chủ trì cập nhật'),
    )

    booking = models.ForeignKey(
        Booking,
        on_delete=models.CASCADE,
        related_name="attendance_logs",
        verbose_name="Cuộc họp"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="attendance_logs",
        verbose_name="Thành viên"
    )
    check_in_at = models.DateTimeField(null=True, blank=True, verbose_name="Giờ vào")
    check_out_at = models.DateTimeField(null=True, blank=True, verbose_name="Giờ ra")
    check_out_source = models.CharField(max_length=30, choices=CHECKOUT_SOURCE_CHOICES, blank=True, null=True, verbose_name="Nguồn ghi nhận ra")
    is_late = models.BooleanField(default=False, verbose_name="Đi trễ")
    late_minutes = models.PositiveIntegerField(default=0, verbose_name="Số phút trễ")
    similarity = models.FloatField(default=0.0, verbose_name="Độ khớp khuôn mặt")
    reason = models.TextField(blank=True, null=True, verbose_name="Lý do xin phép đi trễ / vắng")

    class Meta:
        db_table = "AttendanceLogs"
        unique_together = ('booking', 'user')
        ordering = ['check_in_at']
        verbose_name = "Nhật ký Điểm danh"
        verbose_name_plural = "Nhật ký Điểm danh"

    def __str__(self):
        status = f"Trễ {self.late_minutes}p" if self.is_late else "Đúng giờ"
        return f"{self.user.fullname} - {self.booking.title} ({status})"

    @property
    def duration_minutes(self):
        if self.check_in_at and self.check_out_at and self.check_out_at > self.check_in_at:
            return int((self.check_out_at - self.check_in_at).total_seconds() // 60)
        return None
