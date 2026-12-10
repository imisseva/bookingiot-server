import json
from datetime import timedelta

from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Account
from apps.bookings.models import Booking, MeetingParticipant
from apps.bookings.services import notify_displaced_bookings, overlapping_bookings, slot_availability
from apps.halls.models import Hall
from apps.notifications.models import NotificationQueue


class BookingsUnitAndIntegrationTests(TestCase):
    """Covers U-BK-01..09, I-BK-03, I-BK-05, I-BK-07, I-BK-08, I-BK-09, and I-RP-01."""

    def setUp(self):
        self.admin = Account.objects.create_user(
            username='bk_admin', password='pw', fullname='Admin BK', email='bka@test.vn', role='Admin'
        )
        self.host = Account.objects.create_user(
            username='bk_host', password='pw', fullname='Host BK', email='bkh@test.vn', role='User'
        )
        self.guest = Account.objects.create_user(
            username='bk_guest', password='pw', fullname='Guest BK', email='bkg@test.vn', role='User'
        )
        self.hall1 = Hall.objects.create(name='Hall 1', capacity=20, status='Được sử dụng')
        self.hall2 = Hall.objects.create(name='Hall 2', capacity=10, status='Được sử dụng')
        self.base = timezone.now().replace(minute=0, second=0, microsecond=0) + timedelta(days=1)
        self.client = Client()

    def test_u_bk_01_to_08_overlap_and_slot_availability(self):
        s, e = self.base, self.base + timedelta(hours=2)
        # U-BK-01: available
        self.assertEqual(slot_availability(self.hall1.id, s, e)['state'], 'available')

        # U-BK-03: pending overlap
        pending = Booking.objects.create(
            title='Pending', user=self.host, hall=self.hall1, status='Chưa Duyệt', start_at=s, end_at=e
        )
        self.assertEqual(slot_availability(self.hall1.id, s, e)['state'], 'pending_overlap')

        # U-BK-04: 30-minute post-meeting buffer boundary
        self.assertEqual(
            slot_availability(self.hall1.id, e, e + timedelta(hours=1))['state'],
            'pending_overlap',
        )
        self.assertEqual(
            slot_availability(self.hall1.id, e + timedelta(minutes=29), e + timedelta(hours=1))['state'],
            'pending_overlap',
        )
        self.assertEqual(
            slot_availability(self.hall1.id, e + timedelta(minutes=30), e + timedelta(hours=1))['state'],
            'available',
        )

        # U-BK-05: enclosing / enclosed overlap
        self.assertEqual(
            overlapping_bookings(self.hall1.id, s - timedelta(minutes=30), e + timedelta(minutes=30)).count(), 1
        )
        self.assertEqual(
            overlapping_bookings(self.hall1.id, s + timedelta(minutes=15), e - timedelta(minutes=15)).count(), 1
        )

        # U-BK-07: exclude_id ignores itself
        self.assertEqual(slot_availability(self.hall1.id, s, e, exclude_id=pending.pk)['state'], 'available')

        # U-BK-08: different hall is available
        self.assertEqual(slot_availability(self.hall2.id, s, e)['state'], 'available')

        # U-BK-02: approved -> booked with +30p message
        pending.status = 'Duyệt'
        pending.save()
        avail_booked = slot_availability(self.hall1.id, e + timedelta(minutes=15), e + timedelta(hours=1))
        self.assertEqual(avail_booked['state'], 'booked')
        self.assertIn('+30p', avail_booked['message'])

        # U-BK-06: cancelled / rejected does not block
        pending.status = 'Từ chối'
        pending.save()
        self.assertEqual(slot_availability(self.hall1.id, s, e)['state'], 'available')

    def test_u_bk_09_notify_displaced_bookings(self):
        s, e = self.base, self.base + timedelta(hours=1)
        approved = Booking.objects.create(
            title='Approved', user=self.host, hall=self.hall1, status='Duyệt', start_at=s, end_at=e
        )
        waiting = Booking.objects.create(
            title='Waiting', user=self.guest, hall=self.hall1, status='Chưa Duyệt', start_at=s, end_at=e
        )
        notify_displaced_bookings(approved)
        q = NotificationQueue.objects.filter(recipient=self.guest, notification_type='CONFLICT_ALERT').first()
        self.assertIsNotNone(q)
        self.assertEqual(q.action_url, f'/bookings/{waiting.pk}/reschedule/')
        self.assertFalse(NotificationQueue.objects.filter(recipient=self.host, notification_type='CONFLICT_ALERT').exists())

    def test_i_bk_03_normal_user_cannot_approve_booking(self):
        s, e = self.base, self.base + timedelta(hours=1)
        b = Booking.objects.create(
            title='Need Admin', user=self.host, hall=self.hall1, status='Chưa Duyệt', start_at=s, end_at=e
        )
        self.client.force_login(self.host)
        res = self.client.post(reverse('admin_booking_update_status', args=[b.id]), {'status': 'Duyệt'})
        self.assertIn(res.status_code, (302, 403))
        b.refresh_from_db()
        self.assertEqual(b.status, 'Chưa Duyệt')

    def test_i_bk_05_availability_endpoint(self):
        s, e = self.base, self.base + timedelta(hours=1)
        self.client.force_login(self.host)
        res = self.client.get(
            reverse('booking_availability'),
            {'hall_id': self.hall1.id, 'start_at': s.isoformat(), 'end_at': e.isoformat()},
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()['state'], 'available')

        bad = self.client.get(reverse('booking_availability'), {'hall_id': self.hall1.id})
        self.assertEqual(bad.status_code, 400)

    def test_i_bk_07_08_participants_and_invite_response(self):
        s, e = self.base, self.base + timedelta(hours=1)
        b = Booking.objects.create(
            title='Team Sync', user=self.host, hall=self.hall1, status='Duyệt', start_at=s, end_at=e
        )
        MeetingParticipant.objects.create(booking=b, user=self.host, role='HOST', invite_status='ACCEPTED')

        # Non-host cannot add participant
        self.client.force_login(self.guest)
        res_deny = self.client.post(
            reverse('booking_add_participants', args=[b.id]), {'user_ids': [self.guest.id]}
        )
        self.assertIn(res_deny.status_code, (302, 403))

        # Host adds participant
        self.client.force_login(self.host)
        self.client.post(reverse('booking_add_participants', args=[b.id]), {'user_ids': [self.guest.id]})
        part = MeetingParticipant.objects.filter(booking=b, user=self.guest).first()
        self.assertIsNotNone(part)

        # Guest responds to valid invite token (and 404 on invalid token)
        self.client.force_login(self.guest)
        res_404 = self.client.get(reverse('meeting_invite_respond', args=['invalid-token-xyz']))
        self.assertEqual(res_404.status_code, 404)

        res_acc = self.client.post(
            reverse('meeting_invite_respond', args=[part.invite_token]),
            data=json.dumps({'decision': 'ACCEPTED'}),
            content_type='application/json',
        )
        self.assertEqual(res_acc.status_code, 200)
        part.refresh_from_db()
        self.assertEqual(part.invite_status, 'ACCEPTED')

    def test_i_bk_09_and_i_rp_01_mobile_data_and_excel_export(self):
        self.client.force_login(self.host)
        res_mob = self.client.get(reverse('api_mobile_data'))
        self.assertEqual(res_mob.status_code, 200)

        res_xls = self.client.get(reverse('reports_export_excel'))
        self.assertEqual(res_xls.status_code, 200)
        self.assertIn('spreadsheetml.sheet', res_xls['Content-Type'])
        self.assertGreater(len(res_xls.content), 100)

    def test_standby_status_removed(self):
        self.assertNotIn(('Dự bị', 'Dự bị'), Booking.STATUS_CHOICES)
        b = Booking.objects.create(
            user=self.host,
            hall=self.hall1,
            title='Standby Removed Test',
            start_at=self.base,
            end_at=self.base + timedelta(hours=2),
            status='Chưa Duyệt',
        )
        self.client.force_login(self.admin)
        self.client.post(reverse('admin_booking_update_status', args=[b.id]), {'status': 'Dự bị'})
        b.refresh_from_db()
        self.assertEqual(b.status, 'Chưa Duyệt')

    def test_deadlines_auto_reject_expired_and_alert_upcoming_admin(self):
        from apps.bookings.services import process_booking_deadlines
        now = timezone.now()
        expired = Booking.objects.create(
            user=self.host,
            hall=self.hall1,
            title='Expired Pending',
            start_at=now - timedelta(hours=3),
            end_at=now - timedelta(hours=1),
            status='Chưa Duyệt',
            conflict=True,
        )
        upcoming = Booking.objects.create(
            user=self.host,
            hall=self.hall1,
            title='Upcoming Pending',
            start_at=now + timedelta(minutes=15),
            end_at=now + timedelta(hours=1),
            status='Chưa Duyệt',
        )

        res1 = process_booking_deadlines(now=now)
        self.assertEqual(res1['expired_count'], 1)
        self.assertEqual(res1['urgent_count'], 1)

        expired.refresh_from_db()
        self.assertEqual(expired.status, 'Từ Chối')
        self.assertFalse(expired.conflict)

        urgent_qs = NotificationQueue.objects.filter(
            recipient=self.admin,
            action_url=f'/admin/bookings/?urgent={upcoming.id}',
        )
        self.assertEqual(urgent_qs.count(), 1)

        # Calling again does not duplicate urgent notification
        res2 = process_booking_deadlines(now=now)
        self.assertEqual(res2['urgent_count'], 0)
        self.assertEqual(urgent_qs.count(), 1)

    def test_approve_booking_notifies_admin_about_overlapping_bookings(self):
        b1 = Booking.objects.create(
            user=self.host,
            hall=self.hall1,
            title='Approved Meeting',
            start_at=self.base,
            end_at=self.base + timedelta(hours=2),
            status='Chưa Duyệt',
        )
        b2 = Booking.objects.create(
            user=self.guest,
            hall=self.hall1,
            title='Overlapping Waiting',
            start_at=self.base,
            end_at=self.base + timedelta(hours=2),
            status='Chưa Duyệt',
        )
        self.client.force_login(self.admin)
        res = self.client.post(
            reverse('admin_booking_update_status', args=[b1.id]),
            {'status': 'Duyệt'},
            follow=True,
        )
        self.assertEqual(res.status_code, 200)
        msgs = [str(m) for m in res.context['messages']]
        self.assertTrue(any(f'#{b2.id}' in m and 'Overlapping Waiting' in m for m in msgs))

    def test_host_can_cancel_own_booking_and_non_host_blocked(self):
        b1 = Booking.objects.create(
            user=self.host,
            hall=self.hall1,
            title='Host Cancel Test',
            start_at=self.base,
            end_at=self.base + timedelta(hours=2),
            status='Duyệt',
            conflict=True,
        )
        b2 = Booking.objects.create(
            user=self.guest,
            hall=self.hall1,
            title='Waiting Booking',
            start_at=self.base,
            end_at=self.base + timedelta(hours=2),
            status='Chưa Duyệt',
            conflict=True,
        )

        # Guest cannot cancel host's booking
        self.client.force_login(self.guest)
        res_forbid = self.client.post(
            reverse('booking_cancel', args=[b1.id]),
            HTTP_ACCEPT='application/json',
        )
        self.assertEqual(res_forbid.status_code, 403)
        b1.refresh_from_db()
        self.assertEqual(b1.status, 'Duyệt')

        # Host cancels -> status='Đã Hủy', b2.conflict cleared
        self.client.force_login(self.host)
        res_ok = self.client.post(
            reverse('booking_cancel', args=[b1.id]),
            HTTP_ACCEPT='application/json',
        )
        self.assertEqual(res_ok.status_code, 200)
        b1.refresh_from_db()
        b2.refresh_from_db()
        self.assertEqual(b1.status, 'Đã Hủy')
        self.assertFalse(b1.conflict)
        self.assertFalse(b2.conflict)

        # Admin cannot approve a cancelled booking
        self.client.force_login(self.admin)
        res_admin_try = self.client.post(
            reverse('admin_booking_update_status', args=[b1.id]),
            {'status': 'Duyệt'},
            HTTP_ACCEPT='application/json',
        )
        self.assertEqual(res_admin_try.status_code, 400)
        b1.refresh_from_db()
        self.assertEqual(b1.status, 'Đã Hủy')

    def test_admin_list_hides_past_and_calendar_shows_week_day_including_past(self):
        now = timezone.now()
        past_approved = Booking.objects.create(
            user=self.host,
            hall=self.hall1,
            title='Past Approved Meeting',
            start_at=now - timedelta(days=3, hours=2),
            end_at=now - timedelta(days=3),
            status='Duyệt',
        )
        future_pending = Booking.objects.create(
            user=self.host,
            hall=self.hall1,
            title='Future Pending Meeting',
            start_at=now + timedelta(days=2),
            end_at=now + timedelta(days=2, hours=2),
            status='Chưa Duyệt',
        )

        self.client.force_login(self.admin)
        res_admin = self.client.get(reverse('admin_bookings_list'))
        self.assertEqual(res_admin.status_code, 200)
        self.assertNotContains(res_admin, 'Past Approved Meeting')
        self.assertContains(res_admin, 'Future Pending Meeting')

        past_date = timezone.localdate(past_approved.start_at).isoformat()
        res_week = self.client.get(reverse('calendar_view') + f'?mode=week&date={past_date}')
        self.assertEqual(res_week.status_code, 200)
        self.assertContains(res_week, 'Past Approved Meeting')

        res_day = self.client.get(reverse('calendar_view') + f'?mode=day&date={past_date}')
        self.assertEqual(res_day.status_code, 200)
        self.assertContains(res_day, 'Past Approved Meeting')
