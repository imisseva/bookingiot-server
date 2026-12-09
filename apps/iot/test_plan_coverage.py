import asyncio
import io
import json
from datetime import timedelta
from unittest.mock import patch

from PIL import Image
from channels.layers import InMemoryChannelLayer
from channels.testing import WebsocketCommunicator
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.face_service import FaceExtractionError, generate_deterministic_vector
from apps.accounts.models import Account, FaceProfile
from apps.bookings.models import AttendanceLog, Booking, MeetingParticipant
from apps.halls.models import Hall
from apps.iot.automation import (
    ensure_hall_iot_setup,
    ensure_hall_iot_setup_if_needed,
    hall_supports_iot,
    send_device_command,
)
from apps.iot.consumers import HallDashboardConsumer
from apps.iot.models import AccessEvent, IoTDevice, RaspberryNode, SensorReading
from apps.iot.mqtt_client import _SENSOR_DB_LAST_SAVED, process_mqtt_message
from apps.iot.views import build_hall_live_state
from spacebook.asgi import application


def _dummy_face(name='face_112.jpg'):
    buf = io.BytesIO()
    Image.new('RGB', (112, 112), color=(140, 140, 140)).save(buf, format='JPEG')
    return SimpleUploadedFile(name, buf.getvalue(), content_type='image/jpeg')


class IoTUnitInvariantsTests(TestCase):
    """Unit tests covering AGENTS.md invariants (U-IOT-03, U-IOT-05..09)."""

    def setUp(self):
        _SENSOR_DB_LAST_SAVED.clear()
        self.hall1 = Hall.objects.create(id=1, name='Room 01', capacity=20, status='Được sử dụng', occupancy=3)
        self.hall2 = Hall.objects.create(id=2, name='Room 02', capacity=10, status='Được sử dụng', occupancy=0)
        self.node, _ = ensure_hall_iot_setup(self.hall1)

    def test_u_iot_03_normal_hall_never_auto_creates_iot(self):
        self.assertFalse(hall_supports_iot(self.hall2))
        node, config = ensure_hall_iot_setup_if_needed(self.hall2)
        self.assertIsNone(node)
        self.assertIsNone(config)
        self.assertFalse(RaspberryNode.objects.filter(hall=self.hall2).exists())
        self.assertFalse(IoTDevice.objects.filter(hall=self.hall2).exists())

    def test_u_iot_05_offline_live_state_returns_none_no_mockdata(self):
        dht = IoTDevice.objects.get(hall=self.hall1, code='dht_sensor')
        dht.state = {'temperature': 26.5, 'humidity': 62.0}
        dht.save()
        light = IoTDevice.objects.get(hall=self.hall1, code='light')
        light.state = {'level': 80}
        light.save()

        self.node.is_online = False
        self.node.save()

        live = build_hall_live_state(self.hall1)
        self.assertFalse(live['node_online'])
        for key in ('temperature', 'humidity', 'fire_detected', 'light_level', 'fan_level', 'occupancy'):
            self.assertIsNone(live[key], f'{key} must be None when node is offline')

    def test_u_iot_06_online_without_readings_returns_none_sensors(self):
        self.node.is_online = True
        self.node.save()
        live = build_hall_live_state(self.hall1)
        self.assertTrue(live['node_online'])
        self.assertIsNone(live['temperature'])
        self.assertIsNone(live['humidity'])

    def test_u_iot_07_online_with_readings_returns_exact_values(self):
        self.node.is_online = True
        self.node.save()
        dht = IoTDevice.objects.get(hall=self.hall1, code='dht_sensor')
        dht.state = {'temperature': 24.3, 'humidity': 55.0}
        dht.save()

        live = build_hall_live_state(self.hall1)
        self.assertEqual(live['temperature'], 24.3)
        self.assertEqual(live['humidity'], 55.0)
        self.assertEqual(live['occupancy'], 3)

    @patch('apps.iot.automation.publish_mqtt', return_value=True)
    def test_u_iot_08_mqtt_command_has_both_value_and_payload(self, mock_pub):
        light = IoTDevice.objects.get(hall=self.hall1, code='light')
        send_device_command(light, 'set_level', {'value': 65}, source='MANUAL')
        mock_pub.assert_called_once()
        _topic, packet = mock_pub.call_args[0][0], mock_pub.call_args[0][1]
        self.assertIn('value', packet)
        self.assertIn('payload', packet)
        self.assertEqual(packet['value'], 65)
        self.assertEqual(packet['payload']['value'], 65)

    def test_u_iot_09_incomplete_mqtt_payload_does_not_crash(self):
        process_mqtt_message(f'{self.node.topic_prefix}/sensors', b'{}')
        process_mqtt_message(f'{self.node.topic_prefix}/devices/state', b'{}')
        process_mqtt_message('unknown/topic', b'{"ok": true}')
        process_mqtt_message(f'{self.node.topic_prefix}/sensors', None)


class IoTProtocolV2IntegrationTests(TestCase):
    """Integration tests for Protocol v2.0, controls, live-state APIs (I-IOT-*)."""

    def setUp(self):
        _SENSOR_DB_LAST_SAVED.clear()
        now = timezone.now()
        self.admin = Account.objects.create_user(
            username='admin_iot2', password='pw', fullname='Admin', email='a2@iot.vn', role='Admin'
        )
        self.host = Account.objects.create_user(
            username='host_iot2', password='pw', fullname='Host', email='h2@iot.vn', role='User', face_enrolled=True
        )
        self.invited = Account.objects.create_user(
            username='inv_iot2', password='pw', fullname='Invited', email='i2@iot.vn', role='User', face_enrolled=True
        )
        self.outsider = Account.objects.create_user(
            username='out_iot2', password='pw', fullname='Outsider', email='o2@iot.vn', role='User', face_enrolled=True
        )
        self.host_vec = generate_deterministic_vector('host_iot2')
        self.inv_vec = generate_deterministic_vector('inv_iot2')
        self.out_vec = generate_deterministic_vector('out_iot2')
        FaceProfile.objects.create(user=self.host, vector=self.host_vec)
        FaceProfile.objects.create(user=self.invited, vector=self.inv_vec)
        FaceProfile.objects.create(user=self.outsider, vector=self.out_vec)

        self.hall1 = Hall.objects.create(id=1, name='Room 01', capacity=20, status='Được sử dụng', occupancy=0)
        self.hall2 = Hall.objects.create(id=2, name='Room 02', capacity=12, status='Được sử dụng', occupancy=0)
        self.node, _ = ensure_hall_iot_setup(self.hall1)
        self.node.is_online = True
        self.node.save()

        self.booking = Booking.objects.create(
            title='Active Meeting',
            user=self.host,
            hall=self.hall1,
            status='Duyệt',
            start_at=now - timedelta(minutes=10),
            end_at=now + timedelta(hours=1),
        )
        MeetingParticipant.objects.create(booking=self.booking, user=self.host, role='HOST', invite_status='ACCEPTED')
        self.part = MeetingParticipant.objects.create(
            booking=self.booking, user=self.invited, role='PARTICIPANT', invite_status='PENDING'
        )
        self.client = Client()
        self.headers = {'HTTP_AUTHORIZATION': f'Bearer {self.node.api_key}'}

    def test_i_iot_01_02_recognition_auth_and_room_mismatch(self):
        url = reverse('api_v1_recognitions')
        res_unauth = self.client.post(url, {'request_id': 'r1', 'room_id': 'room-01', 'image': _dummy_face()})
        self.assertEqual(res_unauth.status_code, 401)

        res_mismatch = self.client.post(
            url, {'request_id': 'r2', 'room_id': 'room-99', 'image': _dummy_face()}, **self.headers
        )
        self.assertEqual(res_mismatch.status_code, 403)

    @patch('apps.iot.views.notify_stranger_alert')
    @patch('apps.iot.views.upload_stranger_snapshot', return_value=None)
    @patch('apps.iot.views.extract_single_embedding')
    def test_i_iot_04_05_unknown_and_no_face(self, mock_extract, _mock_upload, _mock_alert):
        url = reverse('api_v1_recognitions')

        mock_extract.return_value = [0.0] * len(self.host_vec)
        res_unk = self.client.post(
            url, {'request_id': 'req_unk', 'room_id': 'room-01', 'image': _dummy_face()}, **self.headers
        )
        self.assertEqual(res_unk.status_code, 200)
        self.assertFalse(res_unk.json()['access']['granted'])
        self.assertEqual(res_unk.json()['access']['reason'], 'unknown_face')

        mock_extract.side_effect = FaceExtractionError('No face detected')
        res_nof = self.client.post(
            url, {'request_id': 'req_nof', 'room_id': 'room-01', 'image': _dummy_face()}, **self.headers
        )
        self.assertEqual(res_nof.status_code, 200)
        self.assertEqual(res_nof.json()['access']['reason'], 'no_face')

    @patch('apps.iot.views.extract_single_embedding')
    def test_i_iot_06_07_08_09_12_meeting_rules_and_idempotency(self, mock_extract):
        url = reverse('api_v1_recognitions')

        # I-IOT-08: invited but PENDING -> invite_not_accepted
        mock_extract.return_value = self.inv_vec
        res = self.client.post(
            url, {'request_id': 'req_pend', 'room_id': 'room-01', 'image': _dummy_face()}, **self.headers
        )
        self.assertEqual(res.json()['access']['reason'], 'invite_not_accepted')

        # I-IOT-07: outsider -> not_invited
        mock_extract.return_value = self.out_vec
        res = self.client.post(
            url, {'request_id': 'req_out', 'room_id': 'room-01', 'image': _dummy_face()}, **self.headers
        )
        self.assertEqual(res.json()['access']['reason'], 'not_invited')

        # I-IOT-09: host authorized + idempotent retry
        mock_extract.return_value = self.host_vec
        res1 = self.client.post(
            url, {'request_id': 'req_host_1', 'room_id': 'room-01', 'image': _dummy_face()}, **self.headers
        )
        self.assertTrue(res1.json()['access']['granted'])
        self.assertEqual(res1.json()['access']['reason'], 'authorized')

        # I-IOT-12: AttendanceLog recorded when IR confirms entry
        process_mqtt_message(
            f'{self.node.topic_prefix}/occupancy/events',
            json.dumps({
                'event_id': 'occ_in_host_1',
                'room_id': 'room-01',
                'type': 'person_entered',
                'direction': 'in',
                'delta': 1,
                'person_id': self.host.id,
                'recognition_request_id': 'req_host_1',
            }).encode(),
        )
        self.assertTrue(AttendanceLog.objects.filter(booking=self.booking, user=self.host).exists())

        res2 = self.client.post(
            url, {'request_id': 'req_host_1', 'room_id': 'room-01', 'image': _dummy_face()}, **self.headers
        )
        self.assertTrue(res2.json()['access']['granted'])
        self.assertEqual(AccessEvent.objects.filter(request_id='req_host_1').count(), 1)

        # I-IOT-06: no active meeting
        self.booking.status = 'Từ chối'
        self.booking.save()
        res_none = self.client.post(
            url, {'request_id': 'req_nomeet', 'room_id': 'room-01', 'image': _dummy_face()}, **self.headers
        )
        self.assertEqual(res_none.json()['access']['reason'], 'no_active_meeting')

    def test_i_iot_13_14_15_node_endpoints(self):
        # I-IOT-15: node config
        res_cfg = self.client.get(reverse('api_node_config'), **self.headers)
        self.assertEqual(res_cfg.status_code, 200)

        # I-IOT-14: telemetry push
        res_tel = self.client.post(
            reverse('api_telemetry_push'),
            data=json.dumps({'temperature_c': 25.5, 'humidity': 58.0, 'fire_detected': False}),
            content_type='application/json',
            **self.headers,
        )
        self.assertEqual(res_tel.status_code, 200)
        self.assertTrue(SensorReading.objects.filter(hall=self.hall1).exists())

        # I-IOT-13: door exit decrements occupancy without going negative
        self.hall1.occupancy = 1
        self.hall1.save()
        res_exit1 = self.client.post(reverse('api_door_exit'), **self.headers)
        self.assertEqual(res_exit1.json()['occupancy'], 0)
        res_exit2 = self.client.post(reverse('api_door_exit'), **self.headers)
        self.assertEqual(res_exit2.json()['occupancy'], 0)
        self.assertTrue(res_exit2.json()['is_anomaly'])

    def test_i_iot_23_24_25_27_28_controls_and_live_apis(self):
        self.client.force_login(self.host)

        # I-IOT-25: open_door rejected
        res_door = self.client.post(
            reverse('iot_device_control', args=[self.hall1.id]),
            data=json.dumps({'cmd_type': 'open_door'}),
            content_type='application/json',
        )
        self.assertEqual(res_door.status_code, 400)

        # I-IOT-24: hall2 has no IoT -> rejected
        res_h2 = self.client.post(
            reverse('iot_device_control', args=[self.hall2.id]),
            data=json.dumps({'cmd_type': 'set_light_level', 'level': 50}),
            content_type='application/json',
        )
        self.assertEqual(res_h2.status_code, 400)

        # I-IOT-23 & 27: offline node blocks control & returns null live-state
        self.node.is_online = False
        self.node.save()
        res_off_ctrl = self.client.post(
            reverse('iot_device_control', args=[self.hall1.id]),
            data=json.dumps({'cmd_type': 'set_light_level', 'level': 50}),
            content_type='application/json',
        )
        self.assertEqual(res_off_ctrl.status_code, 400)

        res_live = self.client.get(reverse('api_hall_live_state', args=[self.hall1.id]))
        self.assertEqual(res_live.status_code, 200)
        self.assertIsNone(res_live.json()['live']['temperature'])

        # I-IOT-28: overview only includes IoT halls
        res_ov = self.client.get(reverse('api_iot_live_overview'))
        self.assertEqual(res_ov.status_code, 200)
        room_ids = [r['hall_id'] for r in res_ov.json()['rooms']]
        self.assertIn(self.hall1.id, room_ids)
        self.assertNotIn(self.hall2.id, room_ids)


class IoTWebSocketTests(SimpleTestCase):
    """WebSocket integration test using InMemoryChannelLayer (I-WS-01, I-WS-03)."""

    @override_settings(
        CHANNEL_LAYERS={'default': {'BACKEND': 'channels.layers.InMemoryChannelLayer'}}
    )
    def test_i_ws_hall_dashboard_receives_group_broadcast(self):
        async def _run():
            communicator = WebsocketCommunicator(application, '/ws/iot/hall/1/')
            connected, _ = await communicator.connect()
            self.assertTrue(connected)

            await communicator.send_json_to({'type': 'PING'})
            pong = await communicator.receive_json_from()
            self.assertEqual(pong, {'type': 'PONG'})

            from channels.layers import get_channel_layer
            layer = get_channel_layer()
            await layer.group_send(
                'iot_hall_ui_1',
                {'type': 'broadcast_notification', 'data': {'type': 'SENSOR_UPDATE', 'temperature': 25.0}},
            )
            msg = await communicator.receive_json_from()
            self.assertEqual(msg['type'], 'SENSOR_UPDATE')
            self.assertEqual(msg['temperature'], 25.0)
            await communicator.disconnect()

        asyncio.run(_run())
