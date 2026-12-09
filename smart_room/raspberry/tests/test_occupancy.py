"""No actual broker, Pi, camera or ESP32 required."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.occupancy import OccupancyService


class FakeMQTT:
    def __init__(self):
        self.connected = True
        self.messages = []

    def publish(self, topic, payload, **kwargs):
        self.messages.append((topic, json.loads(json.dumps(payload)), kwargs))


class TestOccupancy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmp.name) / 'queue.sqlite3')
        self.mqtt = FakeMQTT()
        self.settings = SimpleNamespace(room_id='room-01')
        self.svc = OccupancyService(self.settings, self.mqtt, db_path=self.db_path,
                                    retry_seconds=0)

    def tearDown(self):
        self.svc.close()
        self.tmp.cleanup()

    def test_entry_json_exact_and_ack(self):
        self.assertTrue(self.svc.authorize_entry(session_id='door_abc',
                                                person_id='person_123',
                                                recognition_request_id='rec_000101'))
        self.svc.on_uart({'type':'entry_confirmed', 'session_id':'door_other'})
        self.assertEqual(self.svc.pending_count(),0)
        self.svc.on_uart({'type':'entry_confirmed', 'session_id':'door_abc'})
        self.assertEqual(self.svc.pending_count(),1)
        topic,payload,flags = self.mqtt.messages[-1]
        self.assertEqual(topic,'occupancy/events')
        self.assertEqual(flags,{'qos':1, 'retain':False})
        self.assertEqual(set(payload), {'event_id','room_id','type','direction','delta',
                                        'person_id','recognition_request_id','source','occurred_at'})
        self.assertTrue(payload['event_id'].startswith('occ_'))
        self.assertEqual(payload['room_id'],'room-01')
        self.assertEqual((payload['type'],payload['direction'],payload['delta']),
                         ('person_entered','in',1))
        self.assertEqual(payload['person_id'],'person_123')
        self.assertEqual(payload['recognition_request_id'],'rec_000101')
        self.assertEqual(payload['source'],'infrared_sequence_confirmed')
        self.assertTrue(payload['occurred_at'].endswith('Z'))
        self.svc.on_uart({'type':'entry_confirmed', 'session_id':'door_abc'})
        self.assertEqual(self.svc.pending_count(),1)
        self.svc.on_ack({'event_id':payload['event_id'],'room_id':'room-01',
                         'status':'pending', 'recorded_at':'2026-11-25T06:30:02Z'})
        self.assertEqual(self.svc.pending_count(),1)
        self.svc.on_ack({'event_id':payload['event_id'],'room_id':'wrong',
                         'status':'recorded', 'recorded_at':'2026-11-25T06:30:02Z'})
        self.assertEqual(self.svc.pending_count(),1)
        self.svc.on_ack({'event_id':payload['event_id'],'room_id':'room-01',
                         'status':'recorded','recorded_at':'2026-11-25T06:30:02Z'})
        self.assertEqual(self.svc.pending_count(),0)

    def test_exit_json_identity_is_null(self):
        self.svc.on_uart({'type':'exit_confirmed'})
        payload = self.mqtt.messages[-1][1]
        self.assertEqual((payload['type'],payload['direction'],payload['delta']),
                         ('person_exited','out',-1))
        self.assertIsNone(payload['person_id'])
        self.assertIsNone(payload['recognition_request_id'])

    def test_durable_retry_keeps_same_id_after_restart(self):
        self.mqtt.connected=False
        self.svc.on_uart({'type':'exit_confirmed'})
        self.assertEqual(self.svc.pending_count(),1)
        self.assertFalse(self.mqtt.messages)
        self.svc.close()
        self.svc = OccupancyService(self.settings, self.mqtt, db_path=self.db_path,
                                    retry_seconds=0)
        self.mqtt.connected=True
        self.svc.tick()
        first=self.mqtt.messages[-1][1]
        self.svc.tick()
        second=self.mqtt.messages[-1][1]
        self.assertEqual(first,second)
        self.assertEqual(self.svc.pending_count(),1)
        self.svc.on_ack({'event_id':first['event_id'],'room_id':'room-01',
                         'status':'recorded','recorded_at':'2026-11-25T06:30:02Z'})
        self.assertEqual(self.svc.pending_count(),0)
        self.svc.tick()
        self.assertEqual(self.svc.pending_count(),0)

    def test_overlap_recognition_not_overwritten(self):
        self.assertTrue(self.svc.authorize_entry(session_id='door_1', person_id='1', recognition_request_id='r1'))
        self.assertFalse(self.svc.authorize_entry(session_id='door_2', person_id='2', recognition_request_id='r2'))
        self.svc.on_uart({'type':'command_result', 'device':'door', 'ok':False,'id':'door_1'})
        self.assertTrue(self.svc.authorize_entry(session_id='door_2', person_id='2', recognition_request_id='r2'))


if __name__ == '__main__':
    unittest.main()
