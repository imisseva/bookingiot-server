from datetime import timedelta

from django.test import Client, TestCase, tag
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Account
from apps.bookings.models import Booking
from apps.halls.models import Hall
from apps.notifications.models import NotificationQueue


@tag('e2e')
class BookingLifecycleE2ETests(TestCase):
    """End-to-End journeys E2E-01 & E2E-03 across web views, RBAC, and notifications."""

    def setUp(self):
        self.admin = Account.objects.create_user(
            username='e2e_admin', password='pw', fullname='Admin', email='e2ea@test.vn', role='Admin'
        )
        self.user_a = Account.objects.create_user(
            username='e2e_user_a', password='pw', fullname='User A', email='e2e_a@test.vn', role='User'
        )
        self.user_b = Account.objects.create_user(
            username='e2e_user_b', password='pw', fullname='User B', email='e2e_b@test.vn', role='User'
        )
        self.hall = Hall.objects.create(id=1, name='Room 01', capacity=20, status='Được sử dụng')
        self.start = (timezone.now() + timedelta(days=2)).replace(hour=9, minute=0, second=0, microsecond=0)
        self.end = self.start + timedelta(hours=2)

    def test_e2e_01_booking_create_admin_approve_user_notified(self):
        c_user = Client()
        c_admin = Client()

        # 1. User A logs in and creates booking
        self.assertTrue(c_user.login(username='e2e_user_a', password='pw'))
        res_create = c_user.post(
            reverse('booking_create'),
            {
                'Title': 'E2E Sprint Review',
                'Id_hall': self.hall.id,
                'Attendee': 5,
                'start_at': timezone.localtime(self.start).strftime('%Y-%m-%dT%H:%M'),
                'end_at': timezone.localtime(self.end).strftime('%Y-%m-%dT%H:%M'),
            },
            follow=True,
        )
        self.assertEqual(res_create.status_code, 200)
        booking = Booking.objects.get(title='E2E Sprint Review')
        self.assertEqual(booking.status, 'Chưa Duyệt')

        # 2. Admin approves booking on /admin/bookings/<id>/
        self.assertTrue(c_admin.login(username='e2e_admin', password='pw'))
        res_approve = c_admin.post(
            reverse('admin_booking_update_status', args=[booking.id]),
            {'status': 'Duyệt'},
            follow=True,
        )
        self.assertEqual(res_approve.status_code, 200)
        booking.refresh_from_db()
        self.assertEqual(booking.status, 'Duyệt')

        # 3. User A sees updated booking & notification
        res_my = c_user.get(reverse('my_bookings'))
        self.assertContains(res_my, 'E2E Sprint Review')
        self.assertTrue(NotificationQueue.objects.filter(recipient=self.user_a).exists())

    def test_e2e_03_overlap_blocked_and_rbac_enforced(self):
        Booking.objects.create(
            title='Approved Slot',
            user=self.user_a,
            hall=self.hall,
            status='Duyệt',
            start_at=self.start,
            end_at=self.end,
        )
        c_b = Client()
        self.assertTrue(c_b.login(username='e2e_user_b', password='pw'))

        # Overlapping booking against an approved slot is blocked
        res_dup = c_b.post(
            reverse('booking_create'),
            {
                'Title': 'Conflict Attempt',
                'Id_hall': self.hall.id,
                'Attendee': 3,
                'start_at': timezone.localtime(self.start).strftime('%Y-%m-%dT%H:%M'),
                'end_at': timezone.localtime(self.end).strftime('%Y-%m-%dT%H:%M'),
            },
        )
        self.assertFalse(Booking.objects.filter(title='Conflict Attempt').exists())
        self.assertIn(res_dup.status_code, (200, 302, 400, 409))

        # Normal user cannot open admin pages
        for url_name in ('admin_bookings_list', 'admin_accounts_list'):
            res_adm = c_b.get(reverse(url_name))
            self.assertIn(res_adm.status_code, (302, 403))
