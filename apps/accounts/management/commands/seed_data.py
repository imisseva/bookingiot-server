from django.core.management.base import BaseCommand
from django.utils import timezone
from apps.accounts.models import Account, FaceProfile
from apps.halls.models import Hall
from apps.iot.automation import ensure_hall_iot_setup


class Command(BaseCommand):
    help = 'Khởi tạo cấu hình nền tối thiểu (Tài khoản Admin & Phòng room-01, không sinh dữ liệu giả/mockdata)'

    def handle(self, *args, **options):
        self.stdout.write("Kiểm tra cấu hình nền tối thiểu cho hệ thống SpaceBook IoT...")

        admin_acc = Account.objects.filter(username='admin').first()
        if not admin_acc:
            admin_acc = Account.objects.create_superuser(
                username='admin',
                password='admin123',
                fullname='Quản Trị Viên Hệ Thống',
                email='admin@spacebook.vn',
                phone='0988888888',
                role='Admin',
            )
            self.stdout.write(self.style.SUCCESS("Đã khởi tạo tài khoản quản trị viên mặc định (admin)."))

        for acc in Account.objects.all():
            has_fp = FaceProfile.objects.filter(user=acc).exists()
            if has_fp != acc.face_enrolled:
                acc.face_enrolled = has_fp
                acc.face_enrolled_at = acc.face_enrolled_at or (timezone.now() if has_fp else None)
                acc.save(update_fields=['face_enrolled', 'face_enrolled_at'])

        room1 = Hall.objects.filter(id=1).first()
        if not room1 and not Hall.objects.exists():
            room1 = Hall.objects.create(
                name='Phòng họp thông minh Diamond',
                capacity=30,
                location='Tầng 3 - Khu A',
                description='Trang bị hệ thống điều khiển IoT thông minh gồm đèn chiếu sáng PWM, quạt động cơ DC PWM, cảm biến nhiệt độ - độ ẩm & báo cháy (cửa tự động điều khiển trực tiếp tại Raspberry Pi).',
                status='Được sử dụng',
                auto_mode=False,
                occupancy=0,
            )

        if room1:
            ensure_hall_iot_setup(room1)

        self.stdout.write(self.style.SUCCESS("Hoàn tất kiểm tra cấu hình nền (Không dùng mockdata)."))
