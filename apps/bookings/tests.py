from datetime import timedelta
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone
from apps.accounts.models import Account, FaceProfile
from apps.accounts.face_service import generate_deterministic_vector
from apps.halls.models import Hall
from apps.bookings.models import Booking, MeetingParticipant


class SpaceBookCoreTests(TestCase):
    def setUp(self):
        self.admin = Account.objects.create_superuser(
            username='admin_test',
            password='password123',
            fullname='Admin Test',
            email='admin@test.vn',
            role='Admin',
        )
        self.host = Account.objects.create_user(
            username='host_test',
            password='password123',
            fullname='Host Test',
            email='host@test.vn',
            role='User',
        )
        self.member = Account.objects.create_user(
            username='member_test',
            password='password123',
            fullname='Member Test',
            email='member@test.vn',
            role='User',
        )
        for u in [self.admin, self.host, self.member]:
            u.face_enrolled = True
            u.save()
            FaceProfile.objects.create(user=u, vector=generate_deterministic_vector(u.username))

        self.hall = Hall.objects.create(
            name='Phòng Test IoT 1',
            capacity=30,
            location='Tầng 1',
            status='Được sử dụng',
        )
        self.client = Client()

    def test_login_and_rbac(self):
        res = self.client.post(reverse('login'), {'username': 'host_test', 'password': 'password123'})
        self.assertEqual(res.status_code, 302)

        # User thường không được vào trang duyệt của Admin
        res_adm = self.client.get(reverse('admin_bookings_list'))
        self.assertEqual(res_adm.status_code, 302)

        # Admin vào được
        self.client.login(username='admin_test', password='password123')
        res_ok = self.client.get(reverse('admin_bookings_list'))
        self.assertEqual(res_ok.status_code, 200)

    def test_conflict_detection_and_approval_flow(self):
        self.client.login(username='host_test', password='password123')
        now = timezone.localtime(timezone.now())
        start_1 = (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
        end_1 = start_1 + timedelta(hours=2)

        # Đơn 1
        self.client.post(reverse('booking_store'), {
            'Title': 'Họp Nhóm 1',
            'Id_hall': self.hall.id,
            'Attendee': 10,
            'start_at': start_1.strftime('%Y-%m-%dT%H:%M'),
            'end_at': end_1.strftime('%Y-%m-%dT%H:%M'),
        })
        b1 = Booking.objects.get(title='Họp Nhóm 1')
        self.assertFalse(b1.conflict)

        # Đơn 2 trùng khung giờ tại cùng phòng
        self.client.post(reverse('booking_store'), {
            'Title': 'Họp Nhóm 2 (Trùng)',
            'Id_hall': self.hall.id,
            'Attendee': 12,
            'start_at': (start_1 + timedelta(minutes=30)).strftime('%Y-%m-%dT%H:%M'),
            'end_at': (end_1 + timedelta(minutes=30)).strftime('%Y-%m-%dT%H:%M'),
        })
        b1.refresh_from_db()
        b2 = Booking.objects.get(title='Họp Nhóm 2 (Trùng)')
        self.assertTrue(b1.conflict)
        self.assertTrue(b2.conflict)

        # Admin từ chối Đơn 1 -> Đơn 2 hết bị xung đột
        self.client.login(username='admin_test', password='password123')
        self.client.post(reverse('admin_booking_update_status', args=[b1.id]), {'status': 'Từ Chối'})
        b1.refresh_from_db()
        b2.refresh_from_db()
        self.assertFalse(b1.conflict)
        self.assertFalse(b2.conflict)

        # Admin Duyệt Đơn 2 -> Chủ trì thêm thành viên & Thành viên bấm Accept
        self.client.post(reverse('admin_booking_update_status', args=[b2.id]), {'status': 'Duyệt'})
        b2.refresh_from_db()
        self.assertEqual(b2.status, 'Duyệt')

        # Chủ trì thêm member_test vào cuộc họp
        self.client.login(username='host_test', password='password123')
        self.client.post(reverse('booking_add_participants', args=[b2.id]), {'user_ids': [self.member.id]})
        part = MeetingParticipant.objects.get(booking=b2, user=self.member)
        self.assertEqual(part.invite_status, 'PENDING')

        # Member click vào link lời mời và bấm Accept (Đồng ý)
        self.client.login(username='member_test', password='password123')
        self.client.post(reverse('meeting_invite_respond', args=[part.invite_token]), {'decision': 'ACCEPTED'})
        part.refresh_from_db()
        self.assertEqual(part.invite_status, 'ACCEPTED')
