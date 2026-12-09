import io
from datetime import timedelta
from unittest.mock import patch
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone
from apps.accounts.models import Account, FaceProfile
from apps.accounts.face_service import generate_deterministic_vector
from apps.halls.models import Hall
from apps.bookings.models import Booking, MeetingParticipant, AttendanceLog
from apps.iot.models import AccessEvent, IoTDevice, OccupancyEvent, IoTAlert, SensorReading, DeviceCommand, RaspberryNode
from apps.iot.automation import ensure_hall_iot_setup, evaluate_hall_automation, send_device_command
from apps.iot.mqtt_client import process_mqtt_message, _SENSOR_DB_LAST_SAVED


def _dummy_aligned_face_file(name='aligned_112.jpg'):
    buf = io.BytesIO()
    Image.new('RGB', (112, 112), color=(150, 140, 130)).save(buf, format='JPEG')
    return SimpleUploadedFile(name, buf.getvalue(), content_type='image/jpeg')


class SmartMeetingRoomProtocolV2Tests(TestCase):
    def setUp(self):
        _SENSOR_DB_LAST_SAVED.clear()
        now = timezone.now()
        self.host = Account.objects.create_user(
            username='host_iot',
            password='password123',
            fullname='Host IoT',
            email='host@iot.vn',
            role='User',
            face_enrolled=True,
        )
        self.member = Account.objects.create_user(
            username='member_iot',
            password='password123',
            fullname='Member IoT',
            email='member@iot.vn',
            role='User',
            face_enrolled=True,
        )
        self.member_vec = generate_deterministic_vector('member_iot')
        FaceProfile.objects.create(user=self.host, vector=generate_deterministic_vector('host_iot'))
        FaceProfile.objects.create(user=self.member, vector=self.member_vec)

        self.hall = Hall.objects.create(
            name='Phòng Họp AIoT Room 1',
            capacity=20,
            status='Được sử dụng',
            auto_mode=True,
            occupancy=0,
        )
        self.node, self.config = ensure_hall_iot_setup(self.hall)

        # Phòng họp thứ 2 (không lắp đặt IoT)
        self.normal_hall = Hall.objects.create(
            name='Phòng Họp Thường Không IoT',
            capacity=12,
            status='Được sử dụng',
            auto_mode=False,
            occupancy=0,
        )

        self.booking = Booking.objects.create(
            title='Họp Kiểm Thử IoT v2',
            user=self.host,
            hall=self.hall,
            status='Duyệt',
            start_at=now - timedelta(minutes=15),
            end_at=now + timedelta(hours=1),
            late_grace_minutes=5,
        )
        MeetingParticipant.objects.create(
            booking=self.booking,
            user=self.host,
            role='HOST',
            invite_status='ACCEPTED',
        )
        self.part_member = MeetingParticipant.objects.create(
            booking=self.booking,
            user=self.member,
            role='PARTICIPANT',
            invite_status='PENDING',
        )
        self.client = Client()
        self.bearer_headers = {'HTTP_AUTHORIZATION': f'Bearer {self.node.api_key}'}

    def test_only_room1_has_iot_devices_and_no_door_lock_device(self):
        codes = set(IoTDevice.objects.filter(hall=self.hall).values_list('code', flat=True))
        self.assertEqual(codes, {'light', 'fan', 'dht_sensor', 'fire_sensor'})
        self.assertNotIn('door', codes)

        # Truy cập trang phòng thường và dashboard IoT không được tự sinh thiết bị cho phòng thường
        self.client.login(username='host_iot', password='password123')
        res_normal = self.client.get(reverse('hall_detail', args=[self.normal_hall.id]))
        self.assertEqual(res_normal.status_code, 200)
        self.assertFalse(RaspberryNode.objects.filter(hall=self.normal_hall).exists())
        self.assertEqual(IoTDevice.objects.filter(hall=self.normal_hall).count(), 0)

        res_ov = self.client.get(reverse('iot_dashboard'))
        self.assertEqual(res_ov.status_code, 200)
        self.assertEqual(IoTDevice.objects.filter(hall=self.normal_hall).count(), 0)

    @patch('apps.iot.automation.push_websocket_group')
    @patch('apps.iot.automation.publish_mqtt')
    def test_voice_light_is_not_immediately_turned_off_by_sensor_automation(self, mock_mqtt, _ws):
        light = IoTDevice.objects.get(hall=self.hall, code='light')
        send_device_command(light, 'set_level', {'value': 100}, source='LLM')
        light.refresh_from_db()
        self.assertEqual(light.desired_state['source'], 'LLM')

        evaluate_hall_automation(self.hall, current_temp=29.3)
        light.refresh_from_db()
        self.assertEqual(light.state['level'], 100)
        self.assertEqual(mock_mqtt.call_count, 1)

        self.hall.refresh_from_db()
        self.assertIsNotNone(self.hall.empty_since)
        self.hall.empty_since = timezone.now() - timedelta(seconds=30)
        self.hall.save(update_fields=['empty_since'])
        evaluate_hall_automation(self.hall, current_temp=29.3)
        light.refresh_from_db()
        self.assertEqual(light.state['level'], 100)
        self.assertEqual(mock_mqtt.call_count, 1)

        self.hall.empty_since = timezone.now() - timedelta(seconds=65)
        self.hall.save(update_fields=['empty_since'])
        evaluate_hall_automation(self.hall, current_temp=29.3)
        light.refresh_from_db()
        self.assertEqual(light.state['level'], 0)
        self.assertEqual(mock_mqtt.call_count, 2)

    @patch('apps.iot.automation.push_websocket_group')
    @patch('apps.iot.automation.publish_mqtt')
    def test_entry_only_turns_on_light_if_off_and_never_touches_fan(self, mock_mqtt, _ws):
        from apps.iot.automation import handle_person_entered
        light = IoTDevice.objects.get(hall=self.hall, code='light')
        fan = IoTDevice.objects.get(hall=self.hall, code='fan')
        light.state = {'level': 50}
        light.save(update_fields=['state'])
        fan.state = {'level': 40}
        fan.save(update_fields=['state'])

        # Light already ON -> entry does not send command; fan untouched
        actions = handle_person_entered(self.hall)
        self.assertEqual(actions, [])
        self.assertEqual(mock_mqtt.call_count, 0)
        light.refresh_from_db()
        fan.refresh_from_db()
        self.assertEqual(light.state['level'], 50)
        self.assertEqual(fan.state['level'], 40)

        # Sensor update while occupied -> no auto light/fan adjustments
        res = evaluate_hall_automation(self.hall, current_temp=35.0)
        self.assertEqual(res['actions'], [])
        self.assertEqual(mock_mqtt.call_count, 0)

        # Empty room >= 1 min -> turns off light only, fan stays untouched
        self.hall.occupancy = 0
        self.hall.empty_since = timezone.now() - timedelta(seconds=65)
        self.hall.save(update_fields=['occupancy', 'empty_since'])
        res_empty = evaluate_hall_automation(self.hall, current_temp=35.0)
        self.assertEqual(res_empty['actions'], ['Tắt Đèn PWM (0%)'])
        light.refresh_from_db()
        fan.refresh_from_db()
        self.assertEqual(light.state['level'], 0)
        self.assertEqual(fan.state['level'], 40)
        self.assertEqual(mock_mqtt.call_count, 1)

    def test_v2_recognition_does_not_increment_occupancy_until_ir_mqtt(self):
        with patch('apps.iot.views.extract_single_embedding', return_value=self.member_vec), \
             patch('apps.iot.views.upload_stranger_snapshot', return_value=None):
            res1 = self.client.post(
                reverse('api_v1_recognitions'),
                data={
                    'request_id': 'rec_000101',
                    'room_id': self.node.effective_room_id,
                    'device_id': self.node.effective_device_id,
                    'purpose': 'entry',
                    'image': _dummy_aligned_face_file('scan1.jpg'),
                },
                **self.bearer_headers
            )
        self.assertEqual(res1.status_code, 200)
        data1 = res1.json()
        self.assertTrue(data1['recognized'])
        self.assertFalse(data1['access']['granted'])
        self.assertEqual(data1['access']['reason'], 'invite_not_accepted')

        self.part_member.invite_status = 'ACCEPTED'
        self.part_member.save()

        with patch('apps.iot.views.extract_single_embedding', return_value=self.member_vec):
            res2 = self.client.post(
                reverse('api_v1_recognitions'),
                data={
                    'request_id': 'rec_000102',
                    'room_id': self.node.effective_room_id,
                    'device_id': self.node.effective_device_id,
                    'purpose': 'entry',
                    'image': _dummy_aligned_face_file('scan2.jpg'),
                },
                **self.bearer_headers
            )
        data2 = res2.json()
        self.assertTrue(data2['recognized'])
        self.assertTrue(data2['access']['granted'])
        self.assertEqual(data2['access']['reason'], 'authorized')
        self.assertEqual(data2['person']['id'], f'person_{self.member.id}')

        self.hall.refresh_from_db()
        self.assertEqual(self.hall.occupancy, 0)

        occ_topic = f"{self.node.topic_prefix}/occupancy/events"
        occ_payload = {
            'event_id': 'occ_001001',
            'room_id': self.node.effective_room_id,
            'type': 'person_entered',
            'direction': 'in',
            'delta': 1,
            'person_id': f'person_{self.member.id}',
            'recognition_request_id': 'rec_000102',
            'source': 'infrared_sequence_confirmed',
            'occurred_at': timezone.now().isoformat(),
        }
        r_in = process_mqtt_message(occ_topic, occ_payload)
        self.assertFalse(r_in['duplicate'])
        self.assertEqual(r_in['occupancy'], 1)

        r_dup = process_mqtt_message(occ_topic, occ_payload)
        self.assertTrue(r_dup['duplicate'])
        self.hall.refresh_from_db()
        self.assertEqual(self.hall.occupancy, 1)

        light = IoTDevice.objects.get(hall=self.hall, code='light')
        fan = IoTDevice.objects.get(hall=self.hall, code='fan')
        self.assertGreater(light.state.get('level', 0), 0)
        self.assertEqual(fan.state.get('level', 0), 0)

        log = AttendanceLog.objects.get(booking=self.booking, user=self.member)
        self.assertIsNotNone(log.check_in_at)
        self.assertTrue(log.is_late)

        r_out = process_mqtt_message(occ_topic, {
            'event_id': 'occ_001002',
            'room_id': self.node.effective_room_id,
            'type': 'person_exited',
            'direction': 'out',
            'delta': -1,
            'person_id': None,
            'recognition_request_id': None,
            'source': 'infrared_sequence_confirmed',
            'occurred_at': timezone.now().isoformat(),
        })
        self.assertEqual(r_out['occupancy'], 0)
        light.refresh_from_db()
        fan.refresh_from_db()
        self.assertGreater(light.state.get('level'), 0)
        self.assertEqual(fan.state.get('level', 0), 0)
        self.hall.refresh_from_db()
        self.assertIsNotNone(self.hall.empty_since)

    def test_ajax_light_fan_control_and_realtime_mqtt_sync(self):
        self.client.login(username='host_iot', password='password123')

        # 0. Khi trạm đang Offline -> Giao diện và API trả về "Không nhận được" (None), không cho gửi lệnh giả
        self.node.is_online = False
        self.node.save(update_fields=['is_online'])

        res_offline_page = self.client.get(reverse('hall_detail', args=[self.hall.id]))
        self.assertContains(res_offline_page, 'Không nhận được')

        res_offline_live = self.client.get(reverse('api_hall_live_state', args=[self.hall.id]))
        offline_live = res_offline_live.json()['live']
        self.assertFalse(offline_live['node_online'])
        self.assertIsNone(offline_live['temperature'])
        self.assertIsNone(offline_live['humidity'])
        self.assertIsNone(offline_live['occupancy'])
        self.assertIsNone(offline_live['fire_detected'])

        res_offline_cmd = self.client.post(
            reverse('iot_device_control', args=[self.hall.id]),
            {'cmd_type': 'set_light_level', 'level': '80'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(res_offline_cmd.status_code, 400)

        # 1. Khi Raspberry Pi kết nối Online -> Host bấm bật đèn 80% qua AJAX -> trả snapshot live ngay lập tức
        self.node.is_online = True
        self.node.save(update_fields=['is_online'])

        res_light = self.client.post(
            reverse('iot_device_control', args=[self.hall.id]),
            {'cmd_type': 'set_light_level', 'level': '80'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(res_light.status_code, 200)
        body = res_light.json()
        self.assertTrue(body['ok'])
        self.assertEqual(body['live']['light_level'], 80)
        cmd_id = body['live']['recent_commands'][0]['command_id']

        # 2. Raspberry Pi gửi xác nhận qua MQTT command/result -> lệnh chuyển sang APPLIED
        result_topic = f"{self.node.topic_prefix}/command/result"
        process_mqtt_message(result_topic, {
            'command_id': cmd_id,
            'device': 'light',
            'status': 'applied',
            'reported_value': 80,
        })

        # 3. API live-state phản ánh đúng reported=80 và command status=APPLIED
        res_live = self.client.get(
            reverse('api_hall_live_state', args=[self.hall.id]),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(res_live.status_code, 200)
        live = res_live.json()['live']
        self.assertEqual(live['light_level'], 80)
        self.assertEqual(live['light_reported'], 80)
        self.assertEqual(live['recent_commands'][0]['status'], 'APPLIED')

    def test_mqtt_sensors_throttle_1min_and_fire_alert_and_llm_sync(self):
        sensors_topic = f"{self.node.topic_prefix}/sensors"

        res1 = process_mqtt_message(sensors_topic, {
            'event_id': 'sensor_001',
            'room_id': self.node.effective_room_id,
            'temperature_c': 28.5,
            'humidity': 65.0,
            'fire_detected': False,
        })
        self.assertTrue(res1['saved_to_db'])
        self.assertEqual(SensorReading.objects.filter(hall=self.hall).count(), 1)

        res2 = process_mqtt_message(sensors_topic, {
            'event_id': 'sensor_002',
            'room_id': self.node.effective_room_id,
            'temperature_c': 29.0,
            'humidity': 66.0,
            'fire_detected': False,
        })
        self.assertFalse(res2['saved_to_db'])
        self.assertEqual(SensorReading.objects.filter(hall=self.hall).count(), 1)

        res_fire = process_mqtt_message(sensors_topic, {
            'event_id': 'sensor_003',
            'room_id': self.node.effective_room_id,
            'temperature_c': 68.0,
            'humidity': 30.0,
            'fire_detected': True,
        })
        self.assertTrue(res_fire['saved_to_db'])
        self.assertEqual(SensorReading.objects.filter(hall=self.hall).count(), 2)
        self.assertEqual(IoTAlert.objects.filter(hall=self.hall, alert_type='fire_sensor_triggered').count(), 1)

        state_topic = f"{self.node.topic_prefix}/devices/state"
        process_mqtt_message(state_topic, {
            'event_id': 'state_llm_01',
            'room_id': self.node.effective_room_id,
            'source': 'llm',
            'devices': {
                'fan': {'level': 60},
                'light': {'level': 80},
            },
        })
        fan = IoTDevice.objects.get(hall=self.hall, code='fan')
        light = IoTDevice.objects.get(hall=self.hall, code='light')
        self.assertEqual(fan.reported_state.get('level'), 60)
        self.assertEqual(light.reported_state.get('level'), 80)
        self.assertEqual(DeviceCommand.objects.filter(source='LLM').count(), 2)

    def test_room_detail_visibility_for_normal_user_vs_host(self):
        self.client.login(username='member_iot', password='password123')
        res_user = self.client.get(reverse('hall_detail', args=[self.hall.id]))
        self.assertEqual(res_user.status_code, 200)
        self.assertContains(res_user, 'Thông tin không gian')
        self.assertNotContains(res_user, 'Bảng Điều Khiển Thiết Bị IoT Trực Tiếp')

        self.client.login(username='host_iot', password='password123')
        res_host = self.client.get(reverse('hall_detail', args=[self.hall.id]))
        self.assertEqual(res_host.status_code, 200)
        self.assertContains(res_host, 'Bảng Điều Khiển Thiết Bị IoT Trực Tiếp')
        self.assertNotContains(res_host, 'Kiểm Thử Tín Hiệu Phòng Họp')
        self.assertNotContains(res_host, 'Chốt cửa')

    def test_mqtt_status_payload_boolean_online_field(self):
        status_topic = f"{self.node.topic_prefix}/status"
        res_off = process_mqtt_message(status_topic, {
            'room_id': self.node.effective_room_id,
            'device_id': self.node.effective_device_id,
            'online': False,
        })
        self.assertFalse(res_off)
        self.node.refresh_from_db()
        self.assertFalse(self.node.is_online)

        res_on = process_mqtt_message(status_topic, {
            'room_id': self.node.effective_room_id,
            'device_id': self.node.effective_device_id,
            'online': True,
        })
        self.assertTrue(res_on)
        self.node.refresh_from_db()
        self.assertTrue(self.node.is_online)

    def test_cross_hall_request_id_replay_rejected(self):
        with patch('apps.iot.views.extract_single_embedding', return_value=self.member_vec), \
             patch('apps.iot.views.upload_stranger_snapshot', return_value=None):
            res1 = self.client.post(
                reverse('api_v1_recognitions'),
                data={
                    'request_id': 'rec_cross_001',
                    'room_id': self.node.effective_room_id,
                    'device_id': self.node.effective_device_id,
                    'purpose': 'entry',
                    'image': _dummy_aligned_face_file('cross.jpg'),
                },
                **self.bearer_headers
            )
        self.assertEqual(res1.status_code, 200)

        # Tạo node tạm cho hall khác để thử replay cùng request_id
        other_node, _ = ensure_hall_iot_setup(self.normal_hall)
        with patch('apps.iot.views.extract_single_embedding', return_value=self.member_vec):
            res_replay = self.client.post(
                reverse('api_v1_recognitions'),
                data={
                    'request_id': 'rec_cross_001',
                    'room_id': other_node.effective_room_id,
                    'device_id': other_node.effective_device_id,
                    'purpose': 'entry',
                    'image': _dummy_aligned_face_file('cross2.jpg'),
                },
                HTTP_AUTHORIZATION=f'Bearer {other_node.api_key}',
            )
        self.assertEqual(res_replay.status_code, 403)
        self.assertEqual(res_replay.json()['access']['reason'], 'invalid_request_id')

    def test_mobile_json_hall_detail_and_json_control(self):
        import json as _json
        self.node.is_online = True
        self.node.save(update_fields=['is_online'])
        self.client.login(username='host_iot', password='password123')

        res_detail = self.client.get(reverse('hall_detail', args=[self.hall.id]) + '?format=json')
        self.assertEqual(res_detail.status_code, 200)
        payload = res_detail.json()
        self.assertTrue(payload['can_control'])
        self.assertEqual(payload['hall']['id'], self.hall.id)

        res_ctrl = self.client.post(
            reverse('iot_device_control', args=[self.hall.id]),
            data=_json.dumps({'cmd_type': 'set_fan_level', 'level': 65}),
            content_type='application/json',
        )
        self.assertEqual(res_ctrl.status_code, 200)
        ctrl_json = res_ctrl.json()
        self.assertTrue(ctrl_json['ok'])
        self.assertEqual(ctrl_json['live']['fan_level'], 65)

    def test_recognition_snapshot_avoids_local_when_supabase_ok_or_granted(self):
        import tempfile
        from django.test import override_settings

        with tempfile.TemporaryDirectory() as tmp_media, override_settings(MEDIA_ROOT=tmp_media):
            # 1. Người lạ + Supabase OK -> chỉ lưu snapshot_url, không lưu file local
            with patch('apps.iot.views.extract_single_embedding', return_value=[0.0] * 512), \
                 patch('apps.iot.views.match_face_vector', return_value={'user': None, 'similarity': 0.1}), \
                 patch('apps.iot.views.upload_stranger_snapshot', return_value='https://supabase.test/stranger.jpg'):
                res_unknown = self.client.post(
                    reverse('api_v1_recognitions'),
                    data={
                        'request_id': 'rec_snap_001',
                        'room_id': self.node.effective_room_id,
                        'device_id': self.node.effective_device_id,
                        'purpose': 'entry',
                        'image': _dummy_aligned_face_file('stranger.jpg'),
                    },
                    **self.bearer_headers
                )
            self.assertEqual(res_unknown.status_code, 200)
            ev_unknown = AccessEvent.objects.get(request_id='rec_snap_001')
            self.assertEqual(ev_unknown.snapshot_url, 'https://supabase.test/stranger.jpg')
            self.assertFalse(bool(ev_unknown.snapshot))

            # 2. Hợp lệ (GRANTED) -> không lưu file local
            self.part_member.invite_status = 'ACCEPTED'
            self.part_member.save()
            with patch('apps.iot.views.extract_single_embedding', return_value=self.member_vec):
                res_ok = self.client.post(
                    reverse('api_v1_recognitions'),
                    data={
                        'request_id': 'rec_snap_002',
                        'room_id': self.node.effective_room_id,
                        'device_id': self.node.effective_device_id,
                        'purpose': 'entry',
                        'image': _dummy_aligned_face_file('member.jpg'),
                    },
                    **self.bearer_headers
                )
            self.assertEqual(res_ok.status_code, 200)
            ev_ok = AccessEvent.objects.get(request_id='rec_snap_002')
            self.assertEqual(ev_ok.result, 'GRANTED')
            self.assertFalse(bool(ev_ok.snapshot))

            # 3. Người lạ + Supabase lỗi (None) -> fallback lưu file local
            with patch('apps.iot.views.extract_single_embedding', return_value=[0.0] * 512), \
                 patch('apps.iot.views.match_face_vector', return_value={'user': None, 'similarity': 0.1}), \
                 patch('apps.iot.views.upload_stranger_snapshot', return_value=None):
                res_fallback = self.client.post(
                    reverse('api_v1_recognitions'),
                    data={
                        'request_id': 'rec_snap_003',
                        'room_id': self.node.effective_room_id,
                        'device_id': self.node.effective_device_id,
                        'purpose': 'entry',
                        'image': _dummy_aligned_face_file('fallback.jpg'),
                    },
                    **self.bearer_headers
                )
            self.assertEqual(res_fallback.status_code, 200)
            ev_fallback = AccessEvent.objects.get(request_id='rec_snap_003')
            self.assertIsNone(ev_fallback.snapshot_url)
            self.assertTrue(bool(ev_fallback.snapshot))

    def test_mobile_json_hall_detail_keeps_voice_state_and_skips_stale_devices_state(self):
        light = IoTDevice.objects.get(hall=self.hall, code='light')
        send_device_command(light, 'set_level', {'value': 100}, source='LLM', issued_by=self.host)

        # Even if node is offline, Mobile hall_detail JSON should reflect stored device state
        self.node.is_online = False
        self.node.save(update_fields=['is_online'])
        self.client.login(username='host_iot', password='password123')
        res_detail = self.client.get(reverse('hall_detail', args=[self.hall.id]) + '?format=json')
        self.assertEqual(res_detail.status_code, 200)
        self.assertEqual(res_detail.json()['light_level'], 100)

        # Stale ESP32 devices/state (0%) within 10s must not revert pending 100% command state
        state_topic = f"{self.node.topic_prefix}/devices/state"
        process_mqtt_message(state_topic, {
            'event_id': 'state_stale_01',
            'room_id': self.node.effective_room_id,
            'source': 'esp32',
            'devices': {'light': {'level': 0}},
        })
        light.refresh_from_db()
        self.assertEqual(light.state.get('level'), 100)
        self.assertEqual(light.reported_state.get('level'), 0)
