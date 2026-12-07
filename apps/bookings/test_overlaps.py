from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from django.db import close_old_connections, connections
from django.test import Client, TransactionTestCase, skipUnlessDBFeature

from apps.accounts.models import Account
from apps.bookings.models import Booking, MeetingParticipant
from apps.halls.models import Hall
from apps.notifications.models import NotificationQueue


class BookingOverlapTests(TransactionTestCase):
    def setUp(self):
        self.host = Account.objects.create(username='owner', role='User')
        self.admin = Account.objects.create(username='reviewer', role='Admin')
        self.hall = Hall.objects.create(name='Lotus', capacity=10)
        self.client.force_login(self.host)
        self.slot = dict(hall_id=self.hall.pk, start_at='2030-06-20T14:00', end_at='2030-06-20T15:00')
        self.payload = dict(self.slot, title='Planning', content='Agenda', attendee=4)

    def state(self):
        return self.client.get('/bookings/availability/', self.slot).json()['state']

    def submit(self):
        return self.client.post('/bookings/', self.payload, content_type='application/json')

    @patch('apps.bookings.services.push_websocket_group')
    @patch('apps.bookings.views.notify_booking_status_updated')
    @patch('apps.bookings.views.notify_booking_created')
    @skipUnlessDBFeature('has_select_for_update')
    def test_concurrent_approval_and_reschedule(self, *_):
        self.assertEqual(self.state(), 'available')
        first = self.submit().json()['booking_id']
        self.assertEqual(self.state(), 'pending_overlap')
        second = self.submit().json()['booking_id']
        barrier = Barrier(2)

        def approve(pk):
            close_old_connections()
            try:
                client = Client()
                client.force_login(self.admin)
                barrier.wait(timeout=10)
                return client.post(f'/admin/bookings/{pk}/', {'status': 'Duyệt'}, HTTP_ACCEPT='application/json').status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(approve, (first, second))), [302, 400])
        self.assertEqual(self.state(), 'booked')
        rejection = self.submit()
        self.assertEqual(rejection.status_code, 409)
        self.assertTrue(rejection.json()['ranges'])
        pending = Booking.objects.get(status='Chưa Duyệt')
        notice = NotificationQueue.objects.get(notification_type='CONFLICT_ALERT')
        self.assertEqual(notice.recipient_id, self.host.pk)
        self.assertEqual(notice.action_url, f'/bookings/{pending.pk}/reschedule/')
        draft = self.client.get(notice.action_url, {'format': 'json'}).json()
        self.assertEqual((draft['content'], draft['attendee']), ('Agenda', 4))
        data = dict(self.payload, start_at=self.slot['end_at'], end_at='2030-06-20T16:00')
        other = Account.objects.create(username='other')
        self.client.force_login(other)
        self.assertEqual(self.client.post(notice.action_url, data, content_type='application/json').status_code, 404)
        self.client.force_login(self.host)
        self.assertEqual(self.client.post(notice.action_url, data, content_type='application/json').json()['booking_id'], pending.pk)
        self.assertEqual(Booking.objects.count(), 2)
        self.assertEqual(MeetingParticipant.objects.filter(booking=pending, role='HOST').count(), 1)
        self.assertFalse(Booking.objects.get(pk=pending.pk).conflict)
