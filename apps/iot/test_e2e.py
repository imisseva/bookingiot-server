import io
import json
from datetime import timedelta
from unittest.mock import patch

from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, tag
from django.urls import reverse
from django.utils import timezone

from apps.accounts.face_service import generate_deterministic_vector
from apps.accounts.models import Account, FaceProfile
from apps.bookings.models import AttendanceLog, Booking, MeetingParticipant
from apps.halls.models import Hall
from apps.iot.automation import ensure_hall_iot_setup
from apps.iot.models import IoTDevice
from apps.iot.mqtt_client import _SENSOR_DB_LAST_SAVED, process_mqtt_message


def _face_img():
    buf = io.BytesIO()
    Image.new('RGB', (112, 112), color=(120, 120, 120)).save(buf, format='JPEG')
    return SimpleUploadedFile('scan.jpg', buf.getvalue(), content_type='image/jpeg')


@tag('e2e')
class IoTEndToEndTests(TestCase):
    """End-to-End journeys E2E-02 (offline/online UI + no door) & E2E-04 (Raspberry cycle)."""

    def setUp(self):
        _SENSOR_DB_LAST_SAVED.clear()
        now = timezone.now()
        self.host = Account.objects.create_user(
            username='e2e_iot_host', password='pw', fullname='Host', email='e2e_h@iot.vn', role='User', face_enrolled=True
        )
        self.host_vec = generate_deterministic_vector('e2e_iot_host')
        FaceProfile.objects.create(user=self.host, vector=self.host_vec)

        self.hall = Hall.objects.create(id=1, name='Room 01', capacity=20, status='Được sử dụng', occupancy=0)
        self.node, _ = ensure_hall_iot_setup(self.hall)
        self.booking = Booking.objects.create(
            title='E2E IoT Session',
            user=self.host,
            hall=self.hall,
            status='Duyệt',
            start_at=now - timedelta(minutes=10),
            end_at=now + timedelta(hours=1),
        )
        MeetingParticipant.objects.create(booking=self.booking, user=self.host, role='HOST', invite_status='ACCEPTED')
        self.client = Client()
        self.headers = {'HTTP_AUTHORIZATION': f'Bearer {self.node.api_key}'}

    @patch('apps.iot.automation.publish_mqtt', return_value=True)
    def test_e2e_02_offline_shows_khong_nhan_duoc_and_online_controls_work(self, mock_pub):
        self.client.force_login(self.host)

        # Offline: HTML renders "Không nhận được" and no door lock exists
        self.node.is_online = False
        self.node.save()
        res_off = self.client.get(reverse('iot_hall_detail', args=[self.hall.id]))
        self.assertEqual(res_off.status_code, 200)
        self.assertContains(res_off, 'Không nhận được')
        self.assertFalse(IoTDevice.objects.filter(hall=self.hall, code__in=['door', 'RELAY_LOCK']).exists())

        # Online via MQTT status + sensor telemetry -> host sets light to 70%
        process_mqtt_message(f'{self.node.topic_prefix}/status', json.dumps({'online': True}).encode())
        process_mqtt_message(
            f'{self.node.topic_prefix}/sensors',
            json.dumps({'temperature_c': 23.4, 'humidity': 52.0, 'fire_detected': False}).encode(),
        )
        res_ctrl = self.client.post(
            reverse('iot_device_control', args=[self.hall.id]),
            data=json.dumps({'cmd_type': 'set_light_level', 'level': 70}),
            content_type='application/json',
        )
        self.assertEqual(res_ctrl.status_code, 200)
        self.assertEqual(res_ctrl.json()['live']['light_level'], 70)
        mock_pub.assert_called()

    @patch('apps.iot.views.extract_single_embedding')
    def test_e2e_04_raspberry_entry_and_exit_cycle(self, mock_extract):
        self.node.is_online = True
        self.node.save()
        mock_extract.return_value = self.host_vec

        # 1. Recognition granted -> occupancy stays 0
        res_rec = self.client.post(
            reverse('api_v1_recognitions'),
            {'request_id': 'e2e_rec_1', 'room_id': 'room-01', 'image': _face_img()},
            **self.headers,
        )
        self.assertEqual(res_rec.status_code, 200)
        self.assertTrue(res_rec.json()['access']['granted'])
        self.hall.refresh_from_db()
        self.assertEqual(self.hall.occupancy, 0)

        # 2. MQTT person_entered -> occupancy becomes 1 & AttendanceLog recorded
        process_mqtt_message(
            f'{self.node.topic_prefix}/occupancy/events',
            json.dumps({
                'event_id': 'e2e_occ_in_1',
                'room_id': 'room-01',
                'type': 'person_entered',
                'direction': 'in',
                'delta': 1,
                'person_id': self.host.id,
                'recognition_request_id': 'e2e_rec_1',
            }).encode(),
        )
        self.hall.refresh_from_db()
        self.assertEqual(self.hall.occupancy, 1)
        self.assertTrue(AttendanceLog.objects.filter(booking=self.booking, user=self.host).exists())

        # 3. Door exit -> occupancy becomes 0
        res_exit = self.client.post(reverse('api_door_exit'), **self.headers)
        self.assertEqual(res_exit.status_code, 200)
        self.assertEqual(res_exit.json()['occupancy'], 0)

        # 4. Live-state reflects occupancy=0
        self.client.force_login(self.host)
        res_live = self.client.get(reverse('api_hall_live_state', args=[self.hall.id]))
        self.assertEqual(res_live.json()['live']['occupancy'], 0)
