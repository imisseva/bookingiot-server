"""No live broker: verify offline buffer and reconnect replay with a Paho fake."""
import importlib.util
import json
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class FakeMQTTClient:
    def __init__(self, *args, **kwargs):
        self.sent = []
        self.subscriptions = []
        self.fail = False

    def tls_set_context(self, context): pass
    def reconnect_delay_set(self, **kwargs): pass
    def will_set(self, *args, **kwargs): pass
    def username_pw_set(self, *args, **kwargs): pass
    def subscribe(self, topic, qos):
        self.subscriptions.append(topic)
        return (0, len(self.subscriptions))
    def publish(self, topic, payload, qos=1, retain=False):
        if self.fail:
            return SimpleNamespace(rc=4)
        self.sent.append((topic, json.loads(payload), qos, retain))
        return SimpleNamespace(rc=0)


class TestMQTTReconnect(unittest.TestCase):
    def setUp(self):
        paho = types.ModuleType('paho')
        mqtt_pkg = types.ModuleType('paho.mqtt')
        client = types.ModuleType('paho.mqtt.client')
        client.Client = FakeMQTTClient
        client.CallbackAPIVersion = SimpleNamespace(VERSION2=2)
        client.MQTTv311 = 4
        client.MQTT_ERR_SUCCESS = 0
        mqtt_pkg.client = client
        paho.mqtt = mqtt_pkg
        with patch.dict(sys.modules, {'paho': paho, 'paho.mqtt': mqtt_pkg, 'paho.mqtt.client': client}):
            spec = importlib.util.spec_from_file_location(
                'mqtt_client_under_test', ROOT / 'communication/mqtt_client.py')
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        self.calls = []
        self.acks = []
        s = SimpleNamespace(mqtt_base='room/01', device_id='pi01', room_id='room-01',
                            mqtt_host='broker.example', mqtt_port=8883,
                            mqtt_username='', mqtt_password='')
        self.mqtt = module.RoomMQTT(s, lambda x: None,
                                    on_connected=lambda: self.calls.append('sync'),
                                    on_occupancy_ack=self.acks.append)

    def test_offline_critical_event_and_outbox_flush(self):
        self.mqtt.publish('sensors', {'temperature_c': 22}, qos=0)
        self.mqtt.publish('command/result', {'command_id': 'x1'}, qos=1)
        self.mqtt.publish('alerts', {'event_id': 'a1'}, qos=1)
        self.assertEqual(len(self.mqtt._outbox), 2)
        self.mqtt._on_connect(self.mqtt.client, None, None, SimpleNamespace(is_failure=False), None)
        self.assertTrue(self.mqtt.connected)
        self.assertEqual(len(self.mqtt._outbox), 0)
        self.assertEqual(self.calls, ['sync'])
        topics = [x[0] for x in self.mqtt.client.sent]
        self.assertIn('room/01/command/result', topics)
        self.assertIn('room/01/alerts', topics)
        self.assertIn('room/01/occupancy/ack', self.mqtt.client.subscriptions)
        self.assertNotIn('room/01/sensors', topics)
        self.mqtt._on_disconnect(self.mqtt.client, None, None, 'lost', None)
        self.assertFalse(self.mqtt.connected)

    def test_occupancy_ack_routed_separately(self):
        msg = SimpleNamespace(topic='room/01/occupancy/ack', qos=1,
                              payload=json.dumps({'event_id':'occ_x', 'room_id':'room-01',
                                                  'status':'recorded','recorded_at':'2026-11-25T06:30:02Z'}).encode())
        self.mqtt._on_message(self.mqtt.client, None, msg)
        self.assertEqual(len(self.acks), 1)
        self.assertEqual(self.acks[0]['event_id'], 'occ_x')

    def test_broker_failure_stashes_critical(self):
        self.mqtt._connected.set()
        self.mqtt.client.fail = True
        self.mqtt.publish('command/result', {'command_id': 'q1'}, qos=1)
        self.assertEqual(len(self.mqtt._outbox), 1)
        self.mqtt.client.fail = False
        self.mqtt._flush_outbox()
        self.assertEqual(len(self.mqtt._outbox), 0)


if __name__ == '__main__':
    unittest.main()
