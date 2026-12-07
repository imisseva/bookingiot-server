from django.db import models


class Hall(models.Model):
    STATUS_CHOICES = (
        ('Được sử dụng', 'Được sử dụng'),
        ('Đang bảo trì', 'Đang bảo trì'),
        ('Không thể sử dụng', 'Không thể sử dụng'),
    )

    name = models.CharField(max_length=100, unique=True, verbose_name="Tên phòng họp / hội trường")
    capacity = models.PositiveIntegerField(verbose_name="Sức chứa")
    location = models.CharField(max_length=255, blank=True, null=True, verbose_name="Vị trí")
    description = models.TextField(blank=True, null=True, verbose_name="Mô tả")
    status = models.CharField(max_length=50, choices=STATUS_CHOICES, default='Được sử dụng', verbose_name="Trạng thái")
    image_url = models.CharField(max_length=500, blank=True, null=True, verbose_name="URL ảnh phòng họp (Supabase/CDN)")
    image = models.ImageField(upload_to='halls/', blank=True, null=True, verbose_name="File ảnh phòng họp")

    # IoT Smart Room Fields
    auto_mode = models.BooleanField(default=True, verbose_name="Chế độ Tự động IoT")
    occupancy = models.PositiveIntegerField(default=0, verbose_name="Số người trong phòng hiện tại")
    last_occupied_at = models.DateTimeField(blank=True, null=True, verbose_name="Lần cuối có người")
    empty_since = models.DateTimeField(blank=True, null=True, verbose_name="Phòng trống từ lúc")

    class Meta:
        db_table = "Halls"
        verbose_name = "Phòng họp / Hội trường"
        verbose_name_plural = "Phòng họp / Hội trường"

    def __str__(self):
        return f"{self.name} ({self.capacity} người)"

    @property
    def get_image_url(self):
        if self.image_url:
            return self.image_url
        if self.image:
            try:
                return self.image.url
            except Exception:
                return None
        return None
