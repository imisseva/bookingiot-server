import secrets
from django.db import models
from django.conf import settings
from django.utils import timezone
from apps.halls.models import Hall
from apps.bookings.models import Booking


def generate_node_key():
    return f"rasp_{secrets.token_hex(20)}"


def default_fan_rules():
    return [
        {"min_people": 1, "max_people": 5, "base_speed": 40},
        {"min_people": 6, "max_people": 15, "base_speed": 65},
        {"min_people": 16, "max_people": 999, "base_speed": 85},
    ]


class RaspberryNode(models.Model):
    hall = models.OneToOneField(
        Hall,
        on_delete=models.CASCADE,
        related_name="node",
        verbose_name="Phòng họp gắn Node"
    )
    name = models.CharField(max_length=100, verbose_name="Tên Node Raspberry")
    room_id = models.CharField(
        max_length=50,
        unique=True,
        null=True,
        blank=True,
        verbose_name="Mã phòng giao thức (vd: room-01)"
    )
    device_id = models.CharField(
        max_length=50,
        null=True,
        blank=True,
        verbose_name="Mã thiết bị Pi (vd: pi-room-01)"
    )
    mqtt_topic_prefix = models.CharField(
        max_length=80,
        null=True,
        blank=True,
        verbose_name="Tiền tố Topic MQTT (vd: room/01)"
    )
    api_key = models.CharField(max_length=64, unique=True, default=generate_node_key, verbose_name="Device Token / API Key")
    is_online = models.BooleanField(default=False, verbose_name="Trạng thái Online")
    last_seen = models.DateTimeField(null=True, blank=True, verbose_name="Lần cuối kết nối")
    ip_address = models.CharField(max_length=64, null=True, blank=True, verbose_name="Địa chỉ IP")
    firmware_version = models.CharField(max_length=32, default='2.0.0', verbose_name="Phiên bản Firmware")

    class Meta:
        db_table = "RaspberryNodes"
        verbose_name = "Node Raspberry Pi"
        verbose_name_plural = "Node Raspberry Pi"

    @property
    def effective_room_id(self):
        return self.room_id or f"room-{self.hall_id:02d}"

    @property
    def effective_device_id(self):
        return self.device_id or f"pi-{self.effective_room_id}"

    @property
    def topic_prefix(self):
        """
        Trả về prefix MQTT theo chuẩn v2.0 (ví dụ 'room/01').
        Nếu room_id là 'room-01' -> 'room/01'.
        """
        if self.mqtt_topic_prefix:
            return self.mqtt_topic_prefix.strip('/')
        rid = self.effective_room_id
        if rid.startswith('room-'):
            return f"room/{rid[5:]}"
        return f"room/{self.hall_id:02d}"

    def __str__(self):
        status = "Online" if self.is_online else "Offline"
        return f"{self.name} [{self.effective_room_id}] ({self.hall.name}) - {status}"


class IoTDevice(models.Model):
    DEVICE_TYPES = (
        ('LIGHT_PWM', 'Đèn chiếu sáng (PWM 0-100%)'),
        ('FAN_DC', 'Quạt Động cơ DC (PWM 0-100%)'),
        ('DHT_SENSOR', 'Cảm biến Nhiệt độ & Độ ẩm (DHT)'),
        ('FIRE_SENSOR', 'Cảm biến Báo cháy'),
        ('CAMERA', 'Camera quét khuôn mặt'),
    )

    hall = models.ForeignKey(
        Hall,
        on_delete=models.CASCADE,
        related_name="iot_devices",
        verbose_name="Phòng họp"
    )
    node = models.ForeignKey(
        RaspberryNode,
        on_delete=models.CASCADE,
        related_name="devices",
        null=True,
        blank=True,
        verbose_name="Node điều khiển"
    )
    code = models.CharField(max_length=50, verbose_name="Mã thiết bị (code)")
    name = models.CharField(max_length=100, verbose_name="Tên thiết bị")
    device_type = models.CharField(max_length=30, choices=DEVICE_TYPES, verbose_name="Loại thiết bị IoT")
    state = models.JSONField(default=dict, verbose_name="Trạng thái hiển thị (JSON)")
    desired_state = models.JSONField(default=dict, blank=True, verbose_name="Trạng thái mong muốn (desired_state)")
    reported_state = models.JSONField(default=dict, blank=True, verbose_name="Trạng thái thực tế từ ESP32 (reported_state)")
    pin_config = models.JSONField(default=dict, blank=True, verbose_name="Cấu hình chân GPIO/PWM")
    is_online = models.BooleanField(default=True, verbose_name="Hoạt động")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "IoTDevices"
        unique_together = ('hall', 'code')
        ordering = ['hall', 'code']
        verbose_name = "Thiết bị IoT"
        verbose_name_plural = "Thiết bị IoT"

    def __str__(self):
        return f"[{self.hall.name}] {self.name} ({self.code})"


class DeviceCommand(models.Model):
    SOURCE_CHOICES = (
        ('MANUAL', 'Điều khiển tay trên Dashboard'),
        ('AUTO', 'Tự động hóa IoT (Automation)'),
        ('LLM', 'Điều khiển giọng nói LLM tại Pi'),
    )
    STATUS_CHOICES = (
        ('QUEUED', 'Đang chờ'),
        ('SENT', 'Đã gửi qua MQTT'),
        ('APPLIED', 'Đã thực thi (applied)'),
        ('ACKED', 'Đã xác nhận (ACK)'),
        ('FAILED', 'Thất bại (failed)'),
        ('TIMEOUT', 'Quá thời gian chờ'),
    )

    command_id = models.CharField(max_length=64, unique=True, null=True, blank=True, db_index=True, verbose_name="Mã lệnh MQTT")
    device = models.ForeignKey(
        IoTDevice,
        on_delete=models.CASCADE,
        related_name="commands",
        verbose_name="Thiết bị"
    )
    action = models.CharField(max_length=50, verbose_name="Hành động")
    payload = models.JSONField(default=dict, verbose_name="Tham số điều khiển")
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES, default='MANUAL', verbose_name="Nguồn phát lệnh")
    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Người ra lệnh"
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='QUEUED', verbose_name="Trạng thái lệnh")
    error_message = models.TextField(blank=True, null=True, verbose_name="Chi tiết lỗi")
    expires_at = models.DateTimeField(null=True, blank=True, verbose_name="Hết hạn lệnh")
    created_at = models.DateTimeField(auto_now_add=True)
    acked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "DeviceCommands"
        ordering = ['-created_at']
        verbose_name = "Lệnh điều khiển IoT"
        verbose_name_plural = "Lệnh điều khiển IoT"

    def __str__(self):
        return f"{self.command_id or self.id} {self.device.code} -> {self.action} ({self.status})"


class SensorReading(models.Model):
    hall = models.ForeignKey(
        Hall,
        on_delete=models.CASCADE,
        related_name="sensor_readings",
        verbose_name="Phòng họp"
    )
    temperature = models.FloatField(default=26.0, verbose_name="Nhiệt độ (°C)")
    humidity = models.FloatField(default=60.0, verbose_name="Độ ẩm (%)")
    fire_detected = models.BooleanField(default=False, verbose_name="Phát hiện cháy")
    occupancy = models.PositiveIntegerField(default=0, verbose_name="Số người trong phòng")
    distance_cm = models.FloatField(null=True, blank=True, verbose_name="Khoảng cách (Legacy)")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True, verbose_name="Thời điểm đo")

    class Meta:
        db_table = "SensorReadings"
        ordering = ['-created_at']
        verbose_name = "Dữ liệu Cảm biến"
        verbose_name_plural = "Dữ liệu Cảm biến"

    def __str__(self):
        fire_str = " [CHÁY!]" if self.fire_detected else ""
        return f"{self.hall.name}: {self.temperature}°C, {self.humidity}%, {self.occupancy} người{fire_str}"


class AutomationConfig(models.Model):
    hall = models.OneToOneField(
        Hall,
        on_delete=models.CASCADE,
        related_name="automation_config",
        verbose_name="Phòng họp"
    )
    empty_timeout_minutes = models.PositiveIntegerField(default=3, verbose_name="Thời gian chờ tắt khi phòng trống (phút)")
    temp_threshold = models.FloatField(default=25.0, verbose_name="Ngưỡng nhiệt độ cơ sở (°C)")
    temp_step_percent = models.PositiveIntegerField(default=5, verbose_name="% tăng quạt cho mỗi 1°C vượt ngưỡng")
    fan_rules = models.JSONField(default=default_fan_rules, verbose_name="Quy tắc tốc độ quạt theo số người")
    manual_override_until = models.DateTimeField(null=True, blank=True, verbose_name="Tạm dừng tự động đến")

    class Meta:
        db_table = "AutomationConfigs"
        verbose_name = "Cấu hình Tự động hóa"
        verbose_name_plural = "Cấu hình Tự động hóa"

    def __str__(self):
        return f"Automation({self.hall.name})"


class AccessEvent(models.Model):
    RESULT_CHOICES = (
        ('GRANTED', 'Cấp quyền mở cửa (Khớp khuôn mặt)'),
        ('DENIED_NOT_ACCEPTED', 'Từ chối: Chưa bấm Accept tham gia họp'),
        ('DENIED_NOT_INVITED', 'Từ chối: Không có trong danh sách cuộc họp'),
        ('DENIED_NO_MEETING', 'Từ chối: Không có cuộc họp đang diễn ra'),
        ('UNKNOWN_FACE', 'Cảnh báo: Người lạ (Không khớp dữ liệu)'),
        ('NO_FACE', 'Không tìm thấy khuôn mặt hợp lệ'),
    )

    request_id = models.CharField(
        max_length=64,
        unique=True,
        null=True,
        blank=True,
        db_index=True,
        verbose_name="Mã yêu cầu nhận diện (request_id)"
    )
    hall = models.ForeignKey(
        Hall,
        on_delete=models.CASCADE,
        related_name="access_events",
        verbose_name="Phòng họp"
    )
    booking = models.ForeignKey(
        Booking,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="access_events",
        verbose_name="Cuộc họp"
    )
    matched_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="access_events",
        verbose_name="Thành viên nhận diện được"
    )
    similarity = models.FloatField(null=True, blank=True, verbose_name="Độ tương đồng Cosine")
    result = models.CharField(max_length=30, choices=RESULT_CHOICES, verbose_name="Kết quả xác thực")
    snapshot = models.FileField(upload_to='access_snapshots/', null=True, blank=True, verbose_name="Ảnh chụp từ Camera")
    snapshot_url = models.CharField(max_length=500, blank=True, null=True, verbose_name="URL ảnh chụp Supabase Storage")
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_access_events",
        verbose_name="Người xử lý (Legacy)"
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Thời điểm quét")

    class Meta:
        db_table = "AccessEvents"
        ordering = ['-created_at']
        verbose_name = "Sự kiện Nhận diện Khuôn mặt"
        verbose_name_plural = "Sự kiện Nhận diện Khuôn mặt"

    def __str__(self):
        user_str = self.matched_user.fullname if self.matched_user else "Người lạ"
        return f"[{self.hall.name}] {user_str} - {self.result}"


class OccupancyEvent(models.Model):
    """
    Sự kiện xác nhận 1 người ĐÃ VÀO hoặc ĐÃ RA khỏi phòng (từ chuỗi 2 cảm biến hồng ngoại IR_OUT/IR_IN).
    Xử lý idempotent theo `event_id` UNIQUE.
    """
    EVENT_TYPES = (
        ('person_entered', 'Người đã vào phòng'),
        ('person_exited', 'Người đã ra khỏi phòng'),
        ('anomaly_exit_at_zero', 'Bất thường: Có lượt ra khi phòng đang 0 người'),
    )

    event_id = models.CharField(max_length=64, unique=True, db_index=True, verbose_name="Mã sự kiện (event_id)")
    hall = models.ForeignKey(
        Hall,
        on_delete=models.CASCADE,
        related_name="occupancy_events",
        verbose_name="Phòng họp"
    )
    event_type = models.CharField(max_length=32, choices=EVENT_TYPES, verbose_name="Loại sự kiện")
    direction = models.CharField(max_length=10, verbose_name="Hướng (in/out)")
    delta = models.IntegerField(default=0, verbose_name="Thay đổi sĩ số (+1/-1/0)")
    person = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="occupancy_events",
        verbose_name="Thành viên (null khi đi ra)"
    )
    recognition_request_id = models.CharField(max_length=64, null=True, blank=True, verbose_name="Mã nhận diện liên kết")
    source = models.CharField(max_length=64, default='infrared_sequence_confirmed', verbose_name="Nguồn xác nhận")
    is_anomaly = models.BooleanField(default=False, verbose_name="Đánh dấu bất thường")
    occurred_at = models.DateTimeField(default=timezone.now, verbose_name="Thời điểm xảy ra")
    recorded_at = models.DateTimeField(auto_now_add=True, verbose_name="Thời điểm lưu DB")

    class Meta:
        db_table = "OccupancyEvents"
        ordering = ['-occurred_at']
        verbose_name = "Sự kiện Vào/Ra Phòng"
        verbose_name_plural = "Sự kiện Vào/Ra Phòng"

    def __str__(self):
        return f"[{self.hall.name}] {self.event_type} ({self.delta:+d}) #{self.event_id}"


class IoTAlert(models.Model):
    """
    Lịch sử cảnh báo nghiêm trọng từ ESP32/Raspberry Pi (vd: phát hiện cháy, lỗi thiết bị).
    """
    SEVERITY_CHOICES = (
        ('info', 'Thông tin'),
        ('warning', 'Cảnh báo'),
        ('critical', 'Nghiêm trọng'),
    )

    event_id = models.CharField(max_length=64, unique=True, db_index=True, verbose_name="Mã cảnh báo (event_id)")
    hall = models.ForeignKey(
        Hall,
        on_delete=models.CASCADE,
        related_name="iot_alerts",
        verbose_name="Phòng họp"
    )
    alert_type = models.CharField(max_length=64, verbose_name="Loại cảnh báo")
    severity = models.CharField(max_length=20, choices=SEVERITY_CHOICES, default='critical', verbose_name="Mức độ")
    message = models.TextField(blank=True, default='', verbose_name="Nội dung cảnh báo")
    payload = models.JSONField(default=dict, blank=True, verbose_name="Dữ liệu gốc")
    is_resolved = models.BooleanField(default=False, verbose_name="Đã xử lý")
    detected_at = models.DateTimeField(default=timezone.now, verbose_name="Thời điểm phát hiện")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "IoTAlerts"
        ordering = ['-detected_at']
        verbose_name = "Cảnh báo An toàn IoT"
        verbose_name_plural = "Cảnh báo An toàn IoT"

    def __str__(self):
        return f"[{self.severity.upper()}] {self.hall.name} - {self.alert_type}"
