from django.test import TestCase, Client
from django.urls import reverse
from django.core import mail
from apps.accounts.models import Account
from apps.notifications.models import NotificationQueue
from apps.notifications.services import enqueue_notification


class NotificationQueueTests(TestCase):
    def setUp(self):
        self.admin = Account.objects.create_superuser(
            username='admin_noti',
            password='password123',
            fullname='Admin Noti',
            email='admin@test.vn',
            role='Admin',
        )
        self.user = Account.objects.create_user(
            username='user_noti',
            password='password123',
            fullname='User Noti',
            email='user@test.vn',
            role='User',
        )
        self.client = Client()

    def test_enqueue_and_process_notification(self):
        item = enqueue_notification(
            recipient_user=self.user,
            recipient_email=self.user.email,
            subject="Thử nghiệm gửi mail qua hàng đợi",
            message="Nội dung email kiểm tra hàng đợi và websocket",
            notification_type='BOOKING_CREATED',
            sync=True
        )

        item.refresh_from_db()
        self.assertEqual(item.status, 'SENT')
        self.assertIsNotNone(item.sent_at)
        self.assertGreaterEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[-1].to, [self.user.email])

    def test_admin_notification_queue_view(self):
        self.client.login(username='admin_noti', password='password123')
        response = self.client.get(reverse('admin_notifications_queue'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Hàng Đợi Thông Báo")
