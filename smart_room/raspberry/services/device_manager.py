"""ESP32 UART command ACKs, change-only device state, periodic sensor sync.

No database access: the Web Server owns the database. Pi only publishes
ESP32-reported values and command outcomes over MQTT.
"""
import logging
import queue
import threading
import time
import uuid
from datetime import datetime, timezone

LOG = logging.getLogger(__name__)


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class DeviceManager:
    def __init__(self, settings, mqtt_client, uart, room_manager=None, on_fire_state=None):
        self.settings = settings
        self.mqtt = mqtt_client
        self.uart = uart
        self.on_fire_state = on_fire_state
        self.jobs = queue.Queue(maxsize=64)
        self.pending = {}
        self.completed = {}
        self.lock = threading.Lock()
        self.worker = threading.Thread(target=self._worker, name="device-control", daemon=True)
        self.stop_event = threading.Event()
        self.room_manager = room_manager

        self.awaiting_restore = False
        self.restore_lock = threading.Lock()
        self.state = None                 # Unknown until first ESP32 report
        self._need_state_sync = True      # Publish initial state and after MQTT reconnect
        self.latest_sensor = None         # Latest UART measurement cached only in Pi RAM
        self._last_sensor_publish = None
        self._need_sensor_sync = True
        self.last_fire = None
        self.sensor_interval = float(getattr(settings, "mqtt_sensor_interval", 10.0))
        if self.sensor_interval <= 0:
            raise ValueError("MQTT_SENSOR_INTERVAL_SEC must be > 0")

    def on_esp_boot(self):
        """Web must publish retained desired levels on devices/desired.
        Never treat the ESP32 post-reset zero levels as desired levels.
        """
        with self.restore_lock:
            self.awaiting_restore = True
        LOG.warning('ESP32 rebooted: awaiting Web desired state (devices/desired)')
        self.mqtt.publish('devices/desired/request', {'room_id': self.settings.room_id,
                          'device_id': self.settings.device_id, 'at': utc_now()}, qos=1)

    def on_desired_state(self, obj):
        """Apply server-authoritative desired state after ESP32 boot."""
        if obj.get('room_id') != self.settings.room_id:
            return
        devices = obj.get('devices', {})
        try:
            fan = devices['fan']['level']
            light = devices['light']['level']
        except (KeyError, TypeError):
            LOG.warning('Desired state missing fan/light')
            return
        if type(fan) is not int or type(light) is not int or not all(0 <= x <= 100 for x in (fan, light)):
            LOG.warning('Invalid desired state levels')
            return
        with self.restore_lock:
            if not self.awaiting_restore:
                return
            self.awaiting_restore = False
        try:
            self.uart.send('set_fan', value=fan, source='restore')
            self.uart.send('set_light', value=light, source='restore')
            LOG.info('Restoring Web desired state fan=%d light=%d', fan, light)
        except Exception:
            LOG.exception('Restore failed; waiting for next ESP32 boot/desired sync')
            with self.restore_lock:
                self.awaiting_restore = True

    def start(self):
        self.worker.start()

    def enqueue_command(self, command):
        try:
            self.jobs.put_nowait(command)
        except queue.Full:
            self._send_result(self._result(command, "failed", None, "queue_full"))

    def set_local(self, device, value, source="llm"):
        """Future LLM uses exactly the same validated UART and MQTT path."""
        cmd = {"command_id": source + "_" + uuid.uuid4().hex,
               "device": device, "action": "set_level", "value": value,
               "source": source}
        self.enqueue_command(cmd)
        return cmd["command_id"]

    def _result(self, cmd, status, reported_value, reason=None):
        return {"command_id": cmd.get("command_id"), "room_id": self.settings.room_id,
                "device": cmd.get("device"), "source": cmd.get("source", "web"),
                "status": status, "requested_value": cmd.get("value"),
                "reported_value": reported_value, "reason": reason,
                "applied_at": utc_now()}

    def _send_result(self, result):
        # A command ALWAYS gets a result, even when the desired level was unchanged.
        self.mqtt.publish("command/result", result, qos=1)

    def _mqtt_connected(self):
        # Test doubles without a `connected` property are treated as online.
        return bool(getattr(self.mqtt, "connected", True))

    def on_mqtt_connected(self):
        """Force one current snapshot after MQTT reconnect; no periodic state spam."""
        with self.lock:
            self._need_state_sync = True
            self._need_sensor_sync = True
        # Read values from ESP32 rather than assuming cached values are still true.
        if getattr(self.uart, "connected", True):
            self.uart.send("get_state", source="mqtt_sync")
            self.uart.send("get_sensors", source="mqtt_sync")

    def _worker(self):
        while not self.stop_event.is_set():
            try:
                cmd = self.jobs.get(timeout=0.2)
            except queue.Empty:
                self._expire()
                continue
            try:
                self._execute(cmd)
            except Exception:
                LOG.exception("Command processing failed")
                self._send_result(self._result(cmd, "failed", None, "uart_send_error"))
            finally:
                self.jobs.task_done()
            self._expire()

    def _execute(self, cmd):
        cmd_id = cmd.get("command_id")
        device = cmd.get("device")
        value = cmd.get("value")
        source = cmd.get("source", "web")
        if not isinstance(cmd_id, str) or not 1 <= len(cmd_id) <= 80:
            return
        cmd_room_id = cmd.get("room_id")
        if cmd_room_id is not None and cmd_room_id != self.settings.room_id:
            self._send_result(self._result(cmd, "failed", None, "room_mismatch"))
            return
        with self.lock:
            if cmd_id in self.completed:
                self._send_result(self.completed[cmd_id])
                return
            if cmd_id in self.pending:
                return
        if cmd.get("action") != "set_level" or device not in ("fan", "light"):
            self._send_result(self._result(cmd, "failed", None, "unsupported_action"))
            return
        if type(value) is not int or not 0 <= value <= 100:
            self._send_result(self._result(cmd, "failed", None, "value_out_of_range"))
            return
        if source not in ("web", "automation", "auto", "llm"):
            self._send_result(self._result(cmd, "failed", None, "invalid_source"))
            return
        if source != "llm":
            expires_at = cmd.get("expires_at")
            if not expires_at or not self._not_expired(expires_at):
                self._send_result(self._result(cmd, "failed", None, "expired_or_missing_deadline"))
                return
        with self.lock:
            self.pending[cmd_id] = {"cmd": cmd, "started": time.monotonic()}
        try:
            self.uart.send("set_fan" if device == "fan" else "set_light", value=value,
                           source=source, command_id=cmd_id)
        except Exception:
            with self.lock:
                self.pending.pop(cmd_id, None)
            raise

    @staticmethod
    def _not_expired(value):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return dt.tzinfo is not None and dt > datetime.now(timezone.utc)
        except (TypeError, ValueError, AttributeError):
            return False

    def _expire(self):
        now = time.monotonic()
        with self.lock:
            timed_out = [(k, v) for k, v in self.pending.items() if now - v["started"] > 3.5]
            for k, _ in timed_out:
                self.pending.pop(k, None)
            if len(self.completed) > 512:
                self.completed.clear()  # RAM cache only; no local DB.
        for key, val in timed_out:
            result = self._result(val["cmd"], "failed", None, "uart_timeout")
            self._send_result(result)
            with self.lock:
                self.completed[key] = result

    def tick(self):
        """Call frequently from Pi main loop; UART continues at its own speed."""
        self._expire()
        self.publish_sensors_if_due()

    def publish_sensors_if_due(self):
        if not self._mqtt_connected():
            return
        now = time.monotonic()
        with self.lock:
            if self.latest_sensor is None:
                return
            due = (self._need_sensor_sync or self._last_sensor_publish is None
                   or now - self._last_sensor_publish >= self.sensor_interval)
            if not due:
                return
            sensor = dict(self.latest_sensor)
            self._last_sensor_publish = now
            self._need_sensor_sync = False
        self._publish_sensors(sensor)

    def _publish_sensors(self, sensor):
        payload = {
            "event_id": "sensor_" + uuid.uuid4().hex,
            "room_id": self.settings.room_id,
            "temperature_c": sensor["temperature_c"],
            "fire_detected": sensor["fire_detected"],
            "at": utc_now(),
        }
        if sensor.get("humidity") is not None:
            payload["humidity"] = sensor["humidity"]
        self.mqtt.publish("sensors", payload, qos=0)

    def on_uart(self, obj):
        kind = obj.get("type")
        if kind == "command_result":
            key = obj.get("id")
            with self.lock:
                pending = self.pending.pop(key, None)
            if pending is None:
                return
            cmd = pending["cmd"]
            if obj.get("ok") is True and type(obj.get("value")) is int and 0 <= obj["value"] <= 100:
                result = self._result(cmd, "applied", obj["value"])
            else:
                result = self._result(cmd, "failed", None, obj.get("reason", "esp32_rejected"))
            with self.lock:
                self.completed[key] = result
            self._send_result(result)
        elif kind == "state":
            fan, light = obj.get("fan"), obj.get("light")
            if type(fan) is not int or type(light) is not int or not all(0 <= v <= 100 for v in (fan, light)):
                LOG.warning("ESP32 state invalid: %s", obj)
                return
            new_state = {"fan": fan, "light": light}
            with self.lock:
                changed = new_state != self.state
                self.state = new_state
                connected = self._mqtt_connected()
                must_publish = connected and (changed or self._need_state_sync)
                if not connected:
                    self._need_state_sync = True
                elif must_publish:
                    self._need_state_sync = False
            if self.room_manager is not None:
                self.room_manager.update(fan_level=fan, light_level=light)
            if must_publish and not self.awaiting_restore:
                self.mqtt.publish("devices/state", {
                    "event_id": "state_" + uuid.uuid4().hex,
                    "room_id": self.settings.room_id,
                    "source": obj.get("source", "esp32"), "at": utc_now(),
                    "devices": {"fan": {"level": fan}, "light": {"level": light}}
                }, qos=1, retain=True)
        elif kind == "sensors":
            fire = obj.get("fire_detected")
            if type(fire) is not bool:
                return
            temp = obj.get("temperature_c") if obj.get("temperature_valid") is True else None
            if temp is not None and (type(temp) not in (float, int) or not -50 <= temp <= 100):
                temp = None
            humidity = obj.get("humidity")
            if humidity is not None and (type(humidity) not in (float, int) or not 0 <= humidity <= 100):
                humidity = None
            sensor = {"temperature_c": temp, "fire_detected": fire}
            if humidity is not None:
                sensor["humidity"] = humidity
            if self.room_manager is not None:
                self.room_manager.update(temperature_c=temp, fire_detected=fire)
            if self.on_fire_state is not None:
                try:
                    self.on_fire_state(fire)
                except Exception:
                    LOG.exception("on_fire_state callback failed")
            with self.lock:
                fire_changed = self.last_fire is not None and fire != self.last_fire
                fire_activated = fire and self.last_fire is not True
                self.last_fire = fire
                self.latest_sensor = sensor
                # First reading/connection sync is published by tick immediately.
                if fire_changed:
                    self._need_sensor_sync = True
            if fire_activated:
                self.mqtt.publish("alerts", {
                    "event_id": "fire_" + uuid.uuid4().hex,
                    "room_id": self.settings.room_id,
                    "type": "fire_sensor_triggered", "severity": "critical",
                    "detected_at": utc_now()
                }, qos=1)
            # Publish fire activation AND clearance immediately; temperature alone is throttled.
            if fire_changed:
                self.publish_sensors_if_due()
        elif kind in ("entry_confirmed", "exit_confirmed"):
            LOG.info("Passage forwarded to occupancy service by app UART dispatcher: %s", kind)

    def stop(self):
        self.stop_event.set()
        if self.worker.is_alive():
            self.worker.join(timeout=1.5)
