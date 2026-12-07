from django.db import models
from apps.halls.models import Hall

class Equipment(models.Model):
    TYPE_CHOICES = (
        ('Máy chiếu', 'Máy chiếu'),
        ('Micro', 'Micro'),
        ('Loa', 'Loa'),
        ('Bảng Trắng', 'Bảng Trắng'),
        ('Ổ cắm điện', 'Ổ cắm điện'),
    )

    name = models.CharField(max_length=100, unique=True, verbose_name="Tên thiết bị")
    type = models.CharField(max_length=50, choices=TYPE_CHOICES, verbose_name="Loại thiết bị")
    status = models.BooleanField(default=True, verbose_name="Hoạt động tốt")
    hall = models.ForeignKey(
        Hall,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="equipments",
        verbose_name="Hội trường"
    )

    class Meta:
        db_table = "Equipments"
        verbose_name = "Trang thiết bị"
        verbose_name_plural = "Trang thiết bị"

    def __str__(self):
        return f"{self.name} ({self.type})"
