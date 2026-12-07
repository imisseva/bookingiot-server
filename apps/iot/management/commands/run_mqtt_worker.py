"""
Django Management Command: Chạy tiến trình lắng nghe MQTT Broker (MQTTY over TLS).
Khởi chạy:
    python manage.py run_mqtt_worker
"""

import logging
import time
import uuid

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.iot.mqtt_client import _build_paho_client, process_mqtt_message

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Chạy MQTT Worker kết nối tới MQTTY Broker để nhận sự kiện vào/ra, cảm biến, cảnh báo cháy và trạng thái từ Raspberry Pi."

    def handle(self, *args, **options):
        host = getattr(settings, 'MQTT_BROKER_HOST', 'broker.mqtty.com')
        port = int(getattr(settings, 'MQTT_BROKER_PORT', 8883))
        prefix = getattr(settings, 'MQTT_CLIENT_ID_PREFIX', 'spacebook-backend')
        client_id = f"{prefix}-worker-{uuid.uuid4().hex[:8]}"

        self.stdout.write(self.style.SUCCESS("=" * 64))
        self.stdout.write(self.style.SUCCESS("  SPACEBOOK IOT - MQTT WORKER (PROTOCOL v2.0)"))
        self.stdout.write(self.style.SUCCESS(f"  Broker : {host}:{port} (TLS={getattr(settings, 'MQTT_USE_TLS', True)})"))
        self.stdout.write(self.style.SUCCESS(f"  Client : {client_id}"))
        self.stdout.write(self.style.SUCCESS("=" * 64))

        client = _build_paho_client(client_id)

        def on_connect(c, userdata, flags, reason_code, properties=None):
            if reason_code == 0 or str(reason_code) == 'Success':
                self.stdout.write(self.style.SUCCESS("[MQTT] Đã kết nối Broker thành công! Đang subscribe topics..."))
                topics = [
                    ("room/+/occupancy/events", 1),
                    ("room/+/sensors", 1),
                    ("room/+/alerts", 1),
                    ("room/+/command/result", 1),
                    ("room/+/devices/state", 1),
                    ("room/+/status", 1),
                ]
                for t, qos in topics:
                    c.subscribe(t, qos=qos)
                    self.stdout.write(f"  + Subscribed: {t} (QoS {qos})")
            else:
                self.stderr.write(self.style.ERROR(f"[MQTT] Kết nối thất bại, mã lỗi: {reason_code}"))

        def on_disconnect(c, userdata, disconnect_flags, reason_code, properties=None):
            self.stderr.write(self.style.WARNING(f"[MQTT] Mất kết nối Broker (code={reason_code}). Sẽ tự kết nối lại..."))

        def on_message(c, userdata, msg):
            try:
                payload_text = msg.payload.decode('utf-8', errors='replace')
                self.stdout.write(f"[MQTT IN] {msg.topic} -> {payload_text[:200]}")
                process_mqtt_message(msg.topic, payload_text)
            except Exception as exc:
                logger.exception("Lỗi xử lý tin nhắn MQTT topic=%s: %s", msg.topic, exc)
                self.stderr.write(self.style.ERROR(f"[MQTT ERR] {msg.topic}: {exc}"))

        client.on_connect = on_connect
        client.on_disconnect = on_disconnect
        client.on_message = on_message
        client.reconnect_delay_set(min_delay=1, max_delay=30)

        while True:
            try:
                client.connect(host, port, keepalive=60)
                client.loop_forever()
            except KeyboardInterrupt:
                self.stdout.write(self.style.WARNING("\n[MQTT] Đang dừng MQTT Worker..."))
                client.disconnect()
                break
            except Exception as exc:
                self.stderr.write(self.style.ERROR(f"[MQTT] Lỗi kết nối tới {host}:{port}: {exc}. Thử lại sau 5 giây..."))
                time.sleep(5)
