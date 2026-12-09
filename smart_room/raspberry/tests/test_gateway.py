import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.device_manager import DeviceManager
from services.room_manager import RoomManager


class FakeMQTT:
    def __init__(self):
        self.messages = []
        self.connected = True

    def publish(self, topic, obj, **kwargs):
        if self.connected:
            self.messages.append((topic, obj, kwargs))


class FakeUART:
    def __init__(self):
        self.calls = []

    def send(self, cmd, **kwargs):
        self.calls.append((cmd, kwargs))


class TestGateway(unittest.TestCase):
    def setUp(self):
        self.mqtt = FakeMQTT()
        self.uart = FakeUART()
        self.room = RoomManager()
        self.d = DeviceManager(SimpleNamespace(room_id="room-01", mqtt_sensor_interval=10),
                               self.mqtt, self.uart, self.room)

    def topics(self, topic):
        return [data for name, data, _ in self.mqtt.messages if name == topic]

    def sensor(self, temp, fire=False):
        self.d.on_uart({"type": "sensors", "temperature_valid": True,
                        "temperature_c": temp, "fire_detected": fire})

    def test_web_command_ack(self):
        expires = (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat()
        req = {"command_id": "cmd1", "device": "fan", "action": "set_level",
               "value": 70, "source": "web", "expires_at": expires}
        self.d._execute(req)
        self.assertEqual(self.uart.calls[-1][0], "set_fan")
        self.assertFalse(self.mqtt.messages)
        self.d.on_uart({"type": "command_result", "id": "cmd1", "ok": True, "value": 70})
        self.assertEqual(self.topics("command/result")[-1]["status"], "applied")
        self.assertEqual(self.topics("command/result")[-1]["reported_value"], 70)
        self.d.on_uart({"type": "state", "fan": 70, "light": 0})
        self.assertEqual(len(self.topics("devices/state")), 1)
        self.assertEqual(self.room.snapshot().fan_level, 70)
        self.d._execute(req)
        self.assertEqual(len(self.uart.calls), 1, "Duplicate MQTT must not reexecute UART")
        self.assertEqual(len(self.topics("command/result")), 2, "Duplicate gets cached ACK")

    def test_change_only_state_and_initial_sync(self):
        self.d.on_uart({"type": "state", "fan": 0, "light": 0})
        self.d.on_uart({"type": "state", "fan": 0, "light": 0})
        self.assertEqual(len(self.topics("devices/state")), 1)
        self.d.on_uart({"type": "state", "fan": 0, "light": 60, "source": "llm"})
        self.assertEqual(len(self.topics("devices/state")), 2)
        self.assertEqual(self.topics("devices/state")[-1]["source"], "llm")
        self.assertEqual(self.mqtt.messages[-1][2], {"qos": 1, "retain": True})

    def test_web_command_same_value_still_ack(self):
        expires = (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat()
        self.d.on_uart({"type": "state", "fan": 40, "light": 0})
        self.d._execute({"command_id": "cmd2", "device": "fan", "action": "set_level",
                         "value": 40, "source": "web", "expires_at": expires})
        self.d.on_uart({"type": "command_result", "id": "cmd2", "ok": True, "value": 40})
        self.d.on_uart({"type": "state", "fan": 40, "light": 0})
        self.assertEqual(len(self.topics("command/result")), 1)
        self.assertEqual(len(self.topics("devices/state")), 1)

    def test_sensor_uart_fast_mqtt_periodic_latest_only(self):
        with patch("services.device_manager.time.monotonic", return_value=100.0):
            self.sensor(27.1)
            self.d.tick()
        self.assertEqual(len(self.topics("sensors")), 1)
        with patch("services.device_manager.time.monotonic", return_value=102.5):
            self.sensor(28.2)
            self.d.tick()
        with patch("services.device_manager.time.monotonic", return_value=107.5):
            self.sensor(28.6)
            self.d.tick()
        self.assertEqual(len(self.topics("sensors")), 1)
        with patch("services.device_manager.time.monotonic", return_value=110.0):
            self.d.tick()
        self.assertEqual(len(self.topics("sensors")), 2)
        self.assertEqual(self.topics("sensors")[-1]["temperature_c"], 28.6)
        self.assertEqual(self.room.snapshot().temperature_c, 28.6)

    def test_fire_immediate_and_clear_immediate(self):
        with patch("services.device_manager.time.monotonic", return_value=1.0):
            self.sensor(28.3, False)
            self.d.tick()
        with patch("services.device_manager.time.monotonic", return_value=1.5):
            self.sensor(28.5, True)
        self.assertEqual(len(self.topics("sensors")), 2)
        self.assertTrue(self.topics("sensors")[-1]["fire_detected"])
        self.assertEqual(len(self.topics("alerts")), 1)
        with patch("services.device_manager.time.monotonic", return_value=2.0):
            self.sensor(28.7, True)
        self.assertEqual(len(self.topics("alerts")), 1)
        self.assertEqual(len(self.topics("sensors")), 2)
        with patch("services.device_manager.time.monotonic", return_value=2.5):
            self.sensor(28.7, False)
        self.assertEqual(len(self.topics("sensors")), 3)
        self.assertFalse(self.topics("sensors")[-1]["fire_detected"])

    def test_mqtt_reconnect_sync_once_without_periodic_state(self):
        self.d.on_uart({"type": "state", "fan": 10, "light": 20})
        self.assertEqual(len(self.topics("devices/state")), 1)
        self.mqtt.connected = False
        self.d.on_uart({"type": "state", "fan": 40, "light": 20})
        self.assertEqual(len(self.topics("devices/state")), 1)
        self.mqtt.connected = True
        self.d.on_mqtt_connected()
        self.assertEqual([x[0] for x in self.uart.calls], ["get_state", "get_sensors"])
        self.d.on_uart({"type": "state", "fan": 40, "light": 20})
        self.assertEqual(len(self.topics("devices/state")), 2)
        self.d.on_uart({"type": "state", "fan": 40, "light": 20})
        self.assertEqual(len(self.topics("devices/state")), 2)
        self.sensor(30.0)
        self.d.tick()
        self.assertEqual(len(self.topics("sensors")), 1)

    def test_no_fake_occupancy(self):
        self.d.on_uart({"type": "entry_confirmed"})
        self.assertFalse(self.mqtt.messages)

    def test_llm_uses_same_local_command_path(self):
        key = self.d.set_local("light", 30, "llm")
        self.assertTrue(key.startswith("llm_"))
        c = self.d.jobs.get_nowait()
        self.d._execute(c)
        self.assertEqual(self.uart.calls[-1][0], "set_light")
        self.d.on_uart({"type": "command_result", "id": key, "ok": True, "value": 30})
        self.assertEqual(self.topics("command/result")[-1]["source"], "llm")

    def test_validation(self):
        self.d._execute({"command_id": "bad", "device": "fan", "action": "set_level",
                         "value": 101, "source": "web"})
        self.assertEqual(self.topics("command/result")[-1]["status"], "failed")

    def test_queue_full_reports_failure(self):
        self.d.jobs = __import__("queue").Queue(maxsize=1)
        self.d.enqueue_command({"command_id": "ok"})
        self.d.enqueue_command({"command_id": "full"})
        self.assertEqual(self.topics("command/result")[-1]["reason"], "queue_full")


if __name__ == "__main__":
    unittest.main()
