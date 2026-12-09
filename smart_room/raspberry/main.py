"""Smart Room Raspberry Pi gateway.

Run: python main.py [--camera]  # opens a local OpenCV window
"""
import argparse
import logging
import os
import queue
import signal
import threading
import time

from config import settings
from communication.agent_client import AgentClient
from communication.esp32_uart import Esp32UART
from communication.mqtt_client import RoomMQTT
from communication.image_uploader import ImageUploader
from audio import (
    FireAlarmService,
    VoiceAssistantService,
    ensure_bluetooth_speaker_connected,
)
from services.device_manager import DeviceManager
from services.recognition import RecognitionService
from services.occupancy import OccupancyService
from services.room_manager import RoomManager
from llm.tools import RoomTools
from vision.preview import PreviewBuffer

LOG = logging.getLogger(__name__)


class App:
    def __init__(self, *, camera_window=False, voice_enabled=None):
        self.stop_event = threading.Event()
        self.command_queue = queue.Queue(maxsize=128)
        self.uart = Esp32UART(settings.esp_port, settings.esp_baud, self._on_uart)
        self.mqtt = RoomMQTT(settings, self._on_mqtt, self._on_mqtt_connected,
                             self._on_occupancy_ack, self._on_desired_state)
        self.room = RoomManager()
        self.fire_alarm = FireAlarmService(settings, stop_event=self.stop_event)
        self.devices = DeviceManager(
            settings,
            self.mqtt,
            self.uart,
            self.room,
            on_fire_state=self.fire_alarm.set_fire_detected,
        )
        self.occupancy = OccupancyService(settings, self.mqtt)
        self.future_llm_tools = RoomTools(self.devices, self.room)
        self.upload = ImageUploader(settings)
        self.agent_client = AgentClient(settings)
        self.voice_enabled = settings.voice_enabled if voice_enabled is None else voice_enabled
        self.voice = VoiceAssistantService(
            settings,
            self.agent_client,
            stop_event=self.stop_event,
            fire_active=self.fire_alarm.fire_active,
        ) if self.voice_enabled else None
        self.preview = PreviewBuffer() if camera_window else None
        self.camera_window = camera_window
        self.recognition = RecognitionService(settings, self.upload, self.uart,
                                             self.mqtt, self.preview, self.occupancy)
        self.last_heartbeat = time.monotonic()
        self.heartbeat_pending = None
        self.heartbeat_failures = 0

    def _on_mqtt_connected(self):
        self.devices.on_mqtt_connected()
        self.occupancy.tick()

    def _on_desired_state(self, message):
        self.devices.on_desired_state(message)

    def _on_occupancy_ack(self, message):
        self.occupancy.on_ack(message)

    def _on_uart(self, message):
        if message.get("device") == "door":
            LOG.info("[SERVO RX] %s", message)
        if message.get("type") == "heartbeat":
            self.heartbeat_pending = None
            self.heartbeat_failures = 0
        if message.get("type") == "boot":
            LOG.warning("ESP32 BOOT: request desired state resynchronization")
            self.devices.on_esp_boot()
        self.occupancy.on_uart(message)
        self.devices.on_uart(message)

    def _on_mqtt(self, message):
        try:
            self.command_queue.put_nowait(message)
        except queue.Full:
            LOG.warning("Discarded command: MQTT queue full")

    def start(self):
        if settings.bluetooth_speaker_mac:
            ensure_bluetooth_speaker_connected(
                settings.bluetooth_speaker_mac,
                sink=settings.voice_audio_sink,
                timeout=settings.bluetooth_connect_timeout,
            )
        self.uart.start()
        self.devices.start()
        self.mqtt.start()
        self.recognition.start()
        self.fire_alarm.start()
        if self.voice is not None:
            self.voice.start()
        LOG.info("Gateway started: MQTT TLS + UART + camera + HTTPS + occupancy ACK + voice")

    def loop(self):
        if self.camera_window:
            import cv2
            if os.name == 'posix' and not (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
                raise RuntimeError('OpenCV needs the Raspberry Pi desktop session (DISPLAY/WAYLAND_DISPLAY missing)')
            cv2.namedWindow('Smart Room - Camera / Face Diagnostics', cv2.WINDOW_NORMAL)
        while not self.stop_event.is_set():
            now = time.monotonic()
            if self.heartbeat_pending and now - self.heartbeat_pending > 3.0:
                self.heartbeat_pending = None
                self.heartbeat_failures += 1
                LOG.warning('Heartbeat timeout %d/3', self.heartbeat_failures)
                if self.heartbeat_failures >= 3:
                    LOG.error('ESP32 unresponsive; waiting for USB recovery / ESP32 watchdog, no blind reset')
                    self.heartbeat_failures = 0
            if now - self.last_heartbeat >= (3.0 if self.heartbeat_failures else 60.0):
                self.last_heartbeat = now
                try:
                    self.uart.send('heartbeat', source='pi_watchdog')
                    self.heartbeat_pending = now
                except Exception:
                    LOG.warning('Heartbeat not sent; USB may be disconnected')
            try:
                command = self.command_queue.get(timeout=0.05 if self.camera_window else 0.3)
            except queue.Empty:
                pass
            else:
                if command.get("action") == "recognize_once" and command.get("device") == "camera":
                    if (isinstance(command.get("command_id"), str) and
                        self.devices._not_expired(command.get("expires_at")) and
                        command.get("source") in ("web", "automation", "auto")):
                        self.recognition.request_scan()
                        self.mqtt.publish("command/result", self.devices._result(
                            command, "accepted", None), qos=1)
                else:
                    self.devices.enqueue_command(command)
                self.command_queue.task_done()
            self.devices.tick()
            self.occupancy.tick()
            if self.camera_window:
                frame = self.preview.get_frame()
                if frame is not None:
                    cv2.imshow('Smart Room - Camera / Face Diagnostics', frame)
                if cv2.waitKey(1) & 0xFF in (ord('q'), 27):
                    self.stop_event.set()
        if self.camera_window:
            cv2.destroyAllWindows()

    def stop(self):
        self.stop_event.set()
        if self.voice is not None:
            self.voice.stop()
        self.fire_alarm.stop()
        self.recognition.stop()
        # Last command before closing UART. ESP32 finishes servo travel itself.
        try:
            self.uart.send("lock_door", source="pi_shutdown")
            LOG.info("Requested door lock at 0 degrees on ESP32 shutdown")
        except Exception:
            LOG.exception("Could not request door lock; ESP32 heartbeat watchdog is fallback")
        self.devices.stop()
        self.mqtt.close()
        self.uart.close()
        self.occupancy.close()
        self.upload.close()
        self.agent_client.close()


def main():
    parser = argparse.ArgumentParser(description="Smart Room Pi gateway")
    parser.add_argument('--camera', '--preview', '--preview-window', dest='camera',
                        action='store_true',
                        help='Open live OpenCV camera window on Raspberry Pi desktop (q/Esc to exit)')
    parser.add_argument('--no-voice', dest='no_voice', action='store_true',
                        help='Disable wake-word and voice assistant service')
    args = parser.parse_args()
    logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings.validate()
    app = App(
        camera_window=args.camera or settings.camera_window_enabled,
        voice_enabled=False if args.no_voice else None,
    )

    def shutdown(signum, frame):
        app.stop_event.set()
    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)
    try:
        app.start()
        app.loop()
    finally:
        app.stop()


if __name__ == "__main__":
    main()
