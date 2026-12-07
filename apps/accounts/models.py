from django.db import models
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin


class AccountManager(BaseUserManager):
    def create_user(self, username, password=None, **extra_fields):
        if not username:
            raise ValueError("Tên đăng nhập không được để trống")
        extra_fields.setdefault('role', 'User')
        user = self.model(username=username, **extra_fields)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(self, username, password=None, **extra_fields):
        extra_fields.setdefault('role', 'Admin')
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        return self.create_user(username, password, **extra_fields)


class Account(AbstractBaseUser, PermissionsMixin):
    ROLE_CHOICES = (
        ('Admin', 'Admin'),
        ('User', 'User'),
    )

    username = models.CharField(max_length=50, unique=True, verbose_name="Tên đăng nhập")
    fullname = models.CharField(max_length=100, verbose_name="Họ và tên")
    phone = models.CharField(max_length=15, blank=True, null=True, verbose_name="Số điện thoại")
    email = models.EmailField(max_length=100, blank=True, null=True, verbose_name="Email")
    role = models.CharField(max_length=50, choices=ROLE_CHOICES, default='User', verbose_name="Vai trò")

    face_enrolled = models.BooleanField(default=False, verbose_name="Đã đăng ký khuôn mặt")
    face_enrolled_at = models.DateTimeField(blank=True, null=True, verbose_name="Thời điểm đăng ký khuôn mặt")
    avatar_url = models.CharField(max_length=500, blank=True, null=True, verbose_name="URL ảnh đại diện Supabase")

    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)

    objects = AccountManager()

    USERNAME_FIELD = 'username'
    REQUIRED_FIELDS = ['fullname']

    class Meta:
        db_table = "Accounts"
        verbose_name = "Tài khoản"
        verbose_name_plural = "Tài khoản"

    def __str__(self):
        return f"{self.fullname} ({self.username}) - {self.role}"

    @property
    def is_admin(self):
        return self.role == 'Admin'


class FaceProfile(models.Model):
    user = models.OneToOneField(
        Account,
        on_delete=models.CASCADE,
        related_name="face_profile",
        verbose_name="Tài khoản"
    )
    vector = models.JSONField(default=list, verbose_name="Vector Embedding 512-d")
    samples_count = models.PositiveIntegerField(default=5, verbose_name="Số ảnh mẫu")
    model_name = models.CharField(max_length=100, default='ResNet34-512d', verbose_name="Model AI")
    photo_url = models.CharField(max_length=500, blank=True, null=True, verbose_name="URL ảnh mẫu Supabase")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "FaceProfiles"
        verbose_name = "Hồ sơ Khuôn mặt"
        verbose_name_plural = "Hồ sơ Khuôn mặt"

    def __str__(self):
        return f"FaceProfile({self.user.username} - {len(self.vector)}d)"


class FaceSubmission(models.Model):
    user = models.OneToOneField(Account, on_delete=models.CASCADE, related_name='face_submission')
    vector = models.JSONField()
    samples_count = models.PositiveIntegerField()
    model_name = models.CharField(max_length=100)
    photo_url = models.CharField(max_length=500, blank=True, null=True)
