from unittest.mock import patch

from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import Account
from apps.notifications.models import NotificationQueue
from apps.notifications.services import enqueue_broadcast_batch


class NotificationsPlanCoverageTests(TestCase):
    """Covers U-NT-01, U-NT-02 and I-NT-04."""

    def setUp(self):
        self.admin = Account.objects.create_user(
            username='nt_admin', password='pw', fullname='Admin', email='nta@test.vn', role='Admin'
        )
        self.u1 = Account.objects.create_user(
            username='nt_u1', password='pw', fullname='U1', email='u1@test.vn', role='User'
        )
        self.u2 = Account.objects.create_user(
            username='nt_u2', password='pw', fullname='U2', email='u2@test.vn', role='User'
        )
        self.client = Client()

    @override_settings(USE_REDIS=False, CELERY_TASK_ALWAYS_EAGER=True)
    @patch('apps.notifications.services.run_notification_batch')
    @patch('apps.notifications.services.save_batch_progress')
    def test_u_nt_01_02_enqueue_broadcast_batch(self, _mock_save, mock_run):
        batch, items = enqueue_broadcast_batch(self.admin, [self.u1, self.u2], 'Thông báo', 'Nội dung')
        self.assertEqual(batch['total'], 2)
        self.assertEqual(len(items), 2)
        self.assertEqual(NotificationQueue.objects.filter(notification_type='GENERAL').count(), 2)
        mock_run.assert_called_once()

        empty_batch, empty_items = enqueue_broadcast_batch(self.admin, [], 'Trống', 'Không có người nhận')
        self.assertEqual(empty_batch['total'], 0)
        self.assertEqual(empty_items, [])

    def test_i_nt_04_user_notifications_and_mark_read(self):
        n1 = NotificationQueue.objects.create(
            recipient=self.u1, subject='S1', message='M1', notification_type='GENERAL', status='SENT'
        )
        NotificationQueue.objects.create(
            recipient=self.u2, subject='S2', message='M2', notification_type='GENERAL', status='SENT'
        )

        self.client.force_login(self.u1)
        res = self.client.get(reverse('user_notifications_api'))
        self.assertEqual(res.status_code, 200)
        items = res.json().get('notifications', [])
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['id'], n1.id)

        res_mark = self.client.post(reverse('user_notifications_mark_read'), {'id': n1.id})
        self.assertEqual(res_mark.status_code, 200)
        n1.refresh_from_db()
        self.assertTrue(n1.is_read)
