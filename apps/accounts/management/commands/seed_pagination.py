import random
from datetime import timedelta
from django.core.management.base import BaseCommand
from django.utils import timezone
from apps.accounts.models import Account
from apps.halls.models import Hall
from apps.equipments.models import Equipment
from apps.bookings.models import Booking, MeetingParticipant, AttendanceLog
from apps.bookings.services import recalculate_all_conflicts
from apps.notifications.models import NotificationQueue


class Command(BaseCommand):
    help = 'Tạo thêm dữ liệu phong phú vào Supabase Database để hiển thị phân trang'

    def handle(self, *args, **options):
        self.stdout.write("Bắt đầu tạo dữ liệu phân trang cho hệ thống...")
        now = timezone.now()

        # 1. Thêm 12 tài khoản người dùng thực tế
        new_users_spec = [
            ('hoangnam', 'Hoàng Hải Nam', 'nam.hh@spacebook.vn', '0912111222', 'User'),
            ('phuongthao', 'Trần Phương Thảo', 'thao.tp@spacebook.vn', '0913222333', 'User'),
            ('ducmanh', 'Đỗ Đức Mạnh', 'manh.dd@spacebook.vn', '0914333444', 'User'),
            ('minhtri', 'Nguyễn Minh Trí', 'tri.nm@spacebook.vn', '0915444555', 'User'),
            ('thuha', 'Vũ Thu Hà', 'ha.vt@spacebook.vn', '0916555666', 'User'),
            ('quanghuy', 'Lê Quang Huy', 'huy.lq@spacebook.vn', '0917666777', 'User'),
            ('thanhthao', 'Phạm Thanh Thảo', 'thao.pt@spacebook.vn', '0918777888', 'User'),
            ('vietdung', 'Ngô Việt Dũng', 'dung.nv@spacebook.vn', '0919888999', 'User'),
            ('kimngan', 'Đoàn Kim Ngân', 'ngan.dk@spacebook.vn', '0920999000', 'User'),
            ('tuananh', 'Bùi Tuấn Anh', 'anh.bt@spacebook.vn', '0921111000', 'User'),
            ('maihoa', 'Dương Mai Hoa', 'hoa.dm@spacebook.vn', '0922222111', 'User'),
            ('quocbao', 'Phan Quốc Bảo', 'bao.pq@spacebook.vn', '0923333222', 'User'),
        ]

        users = list(Account.objects.all())
        for uname, fname, email, phone, role in new_users_spec:
            acc, created = Account.objects.get_or_create(
                username=uname,
                defaults={
                    'fullname': fname,
                    'email': email,
                    'phone': phone,
                    'role': role,
                    'face_enrolled': random.choice([True, False]),
                }
            )
            if created:
                acc.set_password('123456')
                acc.save()
            users.append(acc)

        self.stdout.write(self.style.SUCCESS(f"Tổng số tài khoản hiện có: {Account.objects.count()}"))

        # 2. Thêm Thiết bị văn phòng để phân trang
        halls = list(Hall.objects.all())
        extra_equipments = [
            ('Micro hội nghị Rode Wireless GO II', 'Micro', 'Hoạt động tốt'),
            ('Webcam 4K Logitech Brio Ultra HD', 'Máy chiếu', 'Hoạt động tốt'),
            ('Bảng tương tác thông minh Samsung Flip Pro', 'Bảng Trắng', 'Hoạt động tốt'),
            ('Loa thanh Soundbar Harman Kardon Citation', 'Loa', 'Hoạt động tốt'),
            ('Bút trình chiếu laser đa năng Logitech Spotlight', 'Khác', 'Hoạt động tốt'),
            ('Bộ chia cổng HDMI Matrix 4x4 4K', 'Khác', 'Hoạt động tốt'),
            ('Micro cổ ngỗng để bàn Shure MX418', 'Micro', 'Hoạt động tốt'),
            ('Máy chiếu siêu gần Epson EB-735Fi', 'Máy chiếu', 'Cần bảo trì'),
            ('Màn hình di động hiển thị lịch họp 32 inch', 'Màn hình', 'Hoạt động tốt'),
            ('Hệ thống micro hội thảo không dây Bosch Dicentis', 'Micro', 'Hoạt động tốt'),
        ]

        for eq_name, eq_type, eq_status in extra_equipments:
            Equipment.objects.get_or_create(
                name=eq_name,
                defaults={
                    'type': eq_type,
                    'status': (eq_status == 'Hoạt động tốt'),
                    'hall': random.choice(halls) if random.random() > 0.3 else None,
                }
            )

        self.stdout.write(self.style.SUCCESS(f"Tổng số thiết bị văn phòng: {Equipment.objects.count()}"))

        # 3. Thêm 24 Cuộc họp mẫu với nhiều trạng thái và khung giờ
        meeting_topics = [
            ("Họp Sprint Review & Retrospective Sprint 42", 15, "Duyệt"),
            ("Hội thảo Ứng dụng AI & Computer Vision trong Smart City", 25, "Duyệt"),
            ("Kickoff Dự án IoT Gateway Công nghiệp", 10, "Duyệt"),
            ("Phỏng vấn Tuyển dụng Trưởng nhóm Kiến trúc Phần mềm", 5, "Duyệt"),
            ("Đào tạo Kỹ năng Thuyết trình & Đàm phán Khách hàng", 20, "Duyệt"),
            ("Họp Ban Quản trị Chiến lược Kinh doanh Q4", 12, "Duyệt"),
            ("Đánh giá An toàn Thông tin & Pentest Hệ thống", 8, "Duyệt"),
            ("Workshop Thiết kế Trải nghiệm Người dùng UI/UX", 18, "Duyệt"),
            ("Hội nghị Gặp gỡ Đối tác Công nghệ Chiến lược", 30, "Chưa Duyệt"),
            ("Phê duyệt Báo cáo Tài chính & Ngân sách Quý", 10, "Chưa Duyệt"),
            ("Họp Phân tích Yêu cầu Tích hợp MQTT & WebSocket", 8, "Chưa Duyệt"),
            ("Tập huấn Phòng cháy chữa cháy & Cứu nạn văn phòng", 25, "Chưa Duyệt"),
            ("Họp Bàn giao Mã nguồn & Tài liệu Vận hành", 6, "Chưa Duyệt"),
            ("Demo Sản phẩm Giải pháp SpaceBook cho Khách hàng", 14, "Chưa Duyệt"),
            ("Đào tạo Nội bộ: Lập trình Vi điều khiển ESP32", 16, "Dự bị"),
            ("Thảo luận Quy trình Kiểm thử Tự động CI/CD", 7, "Dự bị"),
            ("Họp Giao lưu & Chào đón Nhân viên Mới", 15, "Dự bị"),
            ("Đăng ký Mượn phòng Sự kiện Giao lưu Cuối tuần", 40, "Từ Chối"),
            ("Họp Đột xuất Ngoài giờ Hành chính", 5, "Từ Chối"),
            ("Đăng ký Trùng lịch với Ban Giám đốc", 20, "Từ Chối"),
            ("Họp Kế hoạch Triển khai Hạ tầng Máy chủ", 8, "Đã Hủy"),
            ("Tổng kết Hoạt động Phong trào Văn hóa Doanh nghiệp", 22, "Đã Hủy"),
            ("Họp Điều chỉnh Chính sách Chế độ Nhân viên", 12, "Duyệt"),
            ("Nghiệm thu Giai đoạn 1 Hệ thống SpaceBook IoT", 18, "Duyệt"),
        ]

        base_time = now - timedelta(days=5)
        for i, (topic, attendees, status) in enumerate(meeting_topics):
            h = halls[i % len(halls)]
            u = users[(i + 1) % len(users)]
            
            # Khung giờ họp rải rác từ quá khứ đến tương lai
            day_offset = (i - 10) * 0.8
            start_at = (base_time + timedelta(days=day_offset)).replace(hour=8 + (i % 6) * 2, minute=0, second=0, microsecond=0)
            end_at = start_at + timedelta(hours=2)

            b, created = Booking.objects.get_or_create(
                title=topic,
                defaults={
                    'hall': h,
                    'user': u,
                    'start_at': start_at,
                    'end_at': end_at,
                    'attendee': attendees,
                    'status': status,
                    'requirement': 'Cần máy chiếu, âm thanh và điều hòa tự động' if i % 2 == 0 else '',
                }
            )

            # Thêm người tham gia
            if created:
                MeetingParticipant.objects.get_or_create(
                    booking=b,
                    user=u,
                    defaults={'role': 'HOST', 'invite_status': 'ACCEPTED'}
                )
                
                # Mời thêm 3-4 thành viên
                for member in random.sample(users, min(4, len(users))):
                    if member.id != u.id:
                        MeetingParticipant.objects.get_or_create(
                            booking=b,
                            user=member,
                            defaults={
                                'role': 'PARTICIPANT',
                                'invite_status': random.choice(['ACCEPTED', 'PENDING', 'ACCEPTED'])
                            }
                        )

                # Nếu là cuộc họp đã duyệt và đã diễn ra, tạo log điểm danh
                if status == 'Duyệt' and start_at < now:
                    is_late = (i % 3 == 0)
                    late_min = random.randint(5, 25) if is_late else 0
                    check_in_time = start_at + timedelta(minutes=late_min)
                    check_out_time = end_at - timedelta(minutes=random.randint(0, 10))

                    AttendanceLog.objects.get_or_create(
                        booking=b,
                        user=u,
                        defaults={
                            'check_in_at': check_in_time,
                            'check_out_at': check_out_time,
                            'similarity': round(random.uniform(0.78, 0.96), 3),
                            'is_late': is_late,
                            'late_minutes': late_min,
                        }
                    )

        recalculate_all_conflicts()
        self.stdout.write(self.style.SUCCESS(f"Tổng số cuộc họp: {Booking.objects.count()}"))
        self.stdout.write(self.style.SUCCESS(f"Tổng số bản ghi điểm danh: {AttendanceLog.objects.count()}"))

        # 4. Thêm Hàng đợi Thông báo để phân trang
        for i in range(16):
            target_user = users[i % len(users)]
            NotificationQueue.objects.get_or_create(
                subject=f"Thông báo lịch họp #{i + 1}: {meeting_topics[i % len(meeting_topics)][0][:35]}",
                defaults={
                    'recipient': target_user,
                    'recipient_email': target_user.email,
                    'notification_type': random.choice(['EMAIL_INVITATION', 'EMAIL_REMINDER', 'EMAIL_BOOKING_APPROVED', 'WEBSOCKET']),
                    'status': random.choice(['SENT', 'SENT', 'PENDING', 'FAILED']),
                    'message': f"Xin chào {target_user.fullname}, bạn có lời mời tham gia cuộc họp được phê duyệt trên hệ thống SpaceBook IoT.",
                    'created_at': now - timedelta(hours=i * 3),
                }
            )

        self.stdout.write(self.style.SUCCESS(f"Tổng số thông báo: {NotificationQueue.objects.count()}"))
        self.stdout.write(self.style.SUCCESS("Hoàn tất tạo dữ liệu phân trang thành công!"))
