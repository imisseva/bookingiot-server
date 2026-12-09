
"""MQTT/TLS client for Raspberry Pi Smart Meeting Room.

Features:
- Receive commands from Web Server
- Publish device states, sensors, alerts, and command results
- Log all MQTT RX/TX messages
- Automatic reconnect
- Temporary RAM outbox for important messages
"""

import json
import logging
import ssl
import threading
from collections import deque
from datetime import datetime, timezone

import paho.mqtt.client as mqtt

LOG = logging.getLogger(__name__)


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RoomMQTT:
    def __init__(self, settings, on_command, on_connected=None, on_occupancy_ack=None, on_desired_state=None):
        self.settings = settings
        self.on_command = on_command
        self.on_connected = on_connected
        self.on_occupancy_ack = on_occupancy_ack
        self.on_desired_state = on_desired_state

        self.base = settings.mqtt_base
        self._connected = threading.Event()
        self._outbox_lock = threading.Lock()
        self._outbox = deque(maxlen=256)

        self.client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=settings.device_id,
            protocol=mqtt.MQTTv311
        )

        # MQTT authentication
        if settings.mqtt_username:
            self.client.username_pw_set(
                settings.mqtt_username,
                settings.mqtt_password
            )

        # TLS
        self.client.tls_set_context(ssl.create_default_context())

        # Reconnection
        self.client.reconnect_delay_set(
            min_delay=1,
            max_delay=30
        )

        # MQTT Last Will
        self.client.will_set(
            self.topic("status"),
            self._encode({
                "room_id": settings.room_id,
                "device_id": settings.device_id,
                "status": "offline",
                "online": False,
                "at": utc_now()
            }),
            qos=1,
            retain=True
        )

        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.client.on_disconnect = self._on_disconnect

    @property
    def connected(self):
        return self._connected.is_set()

    def topic(self, suffix):
        return self.base + "/" + suffix

    @staticmethod
    def _encode(value):
        raw = json.dumps(
            value,
            ensure_ascii=False,
            separators=(",", ":")
        ).encode("utf-8")

        if len(raw) > 4096:
            raise ValueError(
                "MQTT message exceeds application limit 4KB"
            )

        return raw

    @staticmethod
    def _display(payload):
        """Convert MQTT bytes to readable text."""
        if isinstance(payload, bytes):
            return payload.decode(
                "utf-8",
                errors="replace"
            )
        return str(payload)

    # =========================================================
    # OFFLINE OUTBOX
    # =========================================================

    def _stash(self, suffix, payload, qos, retain):
        if suffix not in ("command/result", "alerts"):
            return False

        if qos != 1 or retain:
            return False

        with self._outbox_lock:
            if len(self._outbox) == self._outbox.maxlen:
                LOG.error(
                    "[MQTT OUTBOX] Full, dropping oldest message"
                )

            self._outbox.append(
                (suffix, payload, qos, retain)
            )

        LOG.warning(
            "[MQTT QUEUED] topic=%s | payload=%s",
            self.topic(suffix),
            self._display(payload)
        )
        return True

    # =========================================================
    # MQTT PUBLISH
    # =========================================================

    def publish(self, suffix, obj, *, qos=1, retain=False):
        topic = self.topic(suffix)
        payload = self._encode(obj)

        if not self.connected:
            queued = self._stash(
                suffix, payload, qos, retain
            )

            if not queued:
                LOG.warning(
                    "[MQTT NOT SENT] disconnected | topic=%s",
                    topic
                )
            return None

        info = self.client.publish(
            topic,
            payload,
            qos=qos,
            retain=retain
        )

        if info.rc == mqtt.MQTT_ERR_SUCCESS:
            LOG.info(
                "[MQTT TX] topic=%s | qos=%s | retain=%s | payload=%s",
                topic,
                qos,
                retain,
                self._display(payload)
            )
        else:
            LOG.error(
                "[MQTT TX ERROR] topic=%s | rc=%s",
                topic,
                info.rc
            )

            self._stash(
                suffix, payload, qos, retain
            )

        return info

    # =========================================================
    # REPLAY QUEUED MESSAGES
    # =========================================================

    def _flush_outbox(self):
        with self._outbox_lock:
            to_send = list(self._outbox)
            self._outbox.clear()

        if to_send:
            LOG.info(
                "[MQTT OUTBOX] Replaying %d messages",
                len(to_send)
            )

        for index, (suffix, payload, qos, retain) in enumerate(to_send):
            topic = self.topic(suffix)

            info = self.client.publish(
                topic,
                payload,
                qos=qos,
                retain=retain
            )

            if info.rc == mqtt.MQTT_ERR_SUCCESS:
                LOG.info(
                    "[MQTT RETRY TX] topic=%s | payload=%s",
                    topic,
                    self._display(payload)
                )
            else:
                LOG.warning(
                    "[MQTT RETRY ERROR] topic=%s | rc=%s",
                    topic,
                    info.rc
                )

                with self._outbox_lock:
                    for item in reversed(to_send[index:]):
                        self._outbox.appendleft(item)

                break

    # =========================================================
    # MQTT START
    # =========================================================

    def start(self):
        LOG.info(
            "[MQTT CONNECTING] broker=%s:%s | client_id=%s",
            self.settings.mqtt_host,
            self.settings.mqtt_port,
            self.settings.device_id
        )

        self.client.connect_async(
            self.settings.mqtt_host,
            self.settings.mqtt_port,
            keepalive=60
        )

        self.client.loop_start()

    # =========================================================
    # MQTT CONNECTED CALLBACK
    # =========================================================

    def _on_connect(
        self,
        client,
        userdata,
        flags,
        reason_code,
        properties
    ):
        if reason_code.is_failure:
            self._connected.clear()
            LOG.error(
                "[MQTT CONNECTION FAILED] reason=%s",
                reason_code
            )
            return

        self._connected.set()

        LOG.info(
            "[MQTT CONNECTED] broker=%s:%s",
            self.settings.mqtt_host,
            self.settings.mqtt_port
        )

        command_topic = self.topic("command")

        result, mid = client.subscribe(
            command_topic,
            qos=1
        )

        if result == mqtt.MQTT_ERR_SUCCESS:
            LOG.info(
                "[MQTT SUBSCRIBE] topic=%s | qos=1 | mid=%s",
                command_topic,
                mid
            )
        else:
            LOG.error(
                "[MQTT SUBSCRIBE ERROR] topic=%s | rc=%s",
                command_topic,
                result
            )

        # ACK is subscribed BEFORE retrying any occupancy events.
        client.subscribe(self.topic("occupancy/ack"), qos=1)
        client.subscribe(self.topic("devices/desired"), qos=1)

        # Notify server that Raspberry Pi is online
        self.publish(
            "status",
            {
                "room_id": self.settings.room_id,
                "device_id": self.settings.device_id,
                "status": "online",
                "online": True,
                "at": utc_now()
            },
            qos=1,
            retain=True
        )

        self._flush_outbox()

        if self.on_connected is not None:
            try:
                self.on_connected()
            except Exception:
                LOG.exception(
                    "[MQTT ERROR] ESP32 state sync failed"
                )

    # =========================================================
    # MQTT RECEIVE CALLBACK
    # =========================================================

    def _on_message(self, client, userdata, message):
        topic = message.topic
        payload = self._display(message.payload)

        # PRINT EVERY RECEIVED MQTT MESSAGE
        LOG.info(
            "[MQTT RX] topic=%s | qos=%s | payload=%s",
            topic,
            message.qos,
            payload
        )

        if topic == self.topic('devices/desired'):
            try:
                if self.on_desired_state:
                    self.on_desired_state(json.loads(message.payload.decode('utf-8')))
            except Exception:
                LOG.exception('Invalid desired state')
            return

        if topic == self.topic("occupancy/ack"):
            try:
                ack = json.loads(message.payload.decode("utf-8"))
                if self.on_occupancy_ack is not None:
                    self.on_occupancy_ack(ack)
            except (UnicodeError, ValueError):
                LOG.warning("Invalid occupancy ACK JSON")
            except Exception:
                LOG.exception("Occupancy ACK handler failed")
            return

        # Only process device commands
        if topic != self.topic("command"):
            LOG.debug(
                "[MQTT IGNORED] topic=%s",
                topic
            )
            return

        try:
            obj = json.loads(
                message.payload.decode("utf-8")
            )

        except (UnicodeDecodeError, ValueError):
            LOG.warning(
                "[MQTT INVALID JSON] payload=%s",
                payload
            )
            return

        if not isinstance(obj, dict):
            LOG.warning(
                "[MQTT INVALID COMMAND] expected JSON object"
            )
            return

        LOG.info(
            "[MQTT COMMAND] id=%s | device=%s | action=%s | value=%s",
            obj.get("command_id"),
            obj.get("device"),
            obj.get("action"),
            obj.get("value")
        )

        # Queue command for processing by device manager
        try:
            self.on_command(obj)

            LOG.info(
                "[MQTT COMMAND QUEUED] id=%s",
                obj.get("command_id")
            )

        except Exception:
            LOG.exception(
                "[MQTT COMMAND ERROR] id=%s",
                obj.get("command_id")
            )

    # =========================================================
    # MQTT DISCONNECT CALLBACK
    # =========================================================

    def _on_disconnect(
        self,
        client,
        userdata,
        disconnect_flags,
        reason_code,
        properties
    ):
        self._connected.clear()

        LOG.warning(
            "[MQTT DISCONNECTED] reason=%s",
            reason_code
        )

    # =========================================================
    # SHUTDOWN
    # =========================================================

    def close(self):
        LOG.info("[MQTT] Shutting down")

        try:
            self.publish(
                "status",
                {
                    "room_id": self.settings.room_id,
                    "device_id": self.settings.device_id,
                    "status": "offline",
                    "online": False,
                    "at": utc_now()
                },
                qos=1,
                retain=True
            )

        finally:
            self.client.disconnect()
            self.client.loop_stop()
            self._connected.clear()

            LOG.info("[MQTT] Stopped")

