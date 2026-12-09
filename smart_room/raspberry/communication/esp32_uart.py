"""Line-delimited JSON over Raspberry Pi 3.3V UART <-> ESP32 Serial2.

Bounded input, one reader thread, locked writes, callbacks for decoded events.
"""
import glob
import os
import json
import logging
import threading
import time
import uuid

import serial

LOG = logging.getLogger(__name__)
FRAME_LIMIT = 512


class Esp32UART:
    def __init__(self, port, baud, on_message):
        self.port = port
        self.baud = baud
        self.on_message = on_message
        self.serial = None
        self.write_lock = threading.Lock()
        self.stop_event = threading.Event()
        self.thread = None
        self.last_received = 0.0

    def _candidates(self):
        paths = sorted(glob.glob('/dev/serial/by-id/*')) + sorted(glob.glob('/dev/ttyUSB*') + glob.glob('/dev/ttyACM*'))
        if self.port and self.port not in ('auto', '/dev/serial0', '/dev/ttyAMA0'):
            paths.insert(0, self.port)
        return list(dict.fromkeys(paths))

    def _connect(self):
        for path in self._candidates():
            try:
                conn = serial.Serial(path, self.baud, timeout=0.2, write_timeout=2,
                                     dsrdtr=False, rtscts=False)
                # USB CDC/USB-UART may reset ESP32 on open; wait for boot.
                with self.write_lock:
                    self.serial = conn
                LOG.info('[UART] Connected ESP32 candidate %s @ %s', path, self.baud)
                return True
            except (serial.SerialException, OSError) as exc:
                LOG.debug('Serial candidate %s failed: %s', path, exc)
        return False

    def start(self):
        self.thread = threading.Thread(target=self._read_loop, name='esp32-usb', daemon=True)
        self.thread.start()

    @property
    def connected(self):
        return self.serial is not None and self.serial.is_open

    def send(self, command, *, value=None, source="system", command_id=None, recognition_request_id=None):
        if not self.connected:
            raise RuntimeError("ESP32 USB serial disconnected")
        msg = {"id": command_id or "pi-" + uuid.uuid4().hex[:16], "cmd": command, "source": source}
        if value is not None:
            msg["value"] = value
        if recognition_request_id is not None:
            msg["recognition_request_id"] = recognition_request_id
        raw = json.dumps(msg, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
        if len(raw) > FRAME_LIMIT:
            raise ValueError("Oversized UART message")
        with self.write_lock:
            if not self.connected:
                raise RuntimeError("ESP32 USB serial disconnected")
            self.serial.write(raw)
            self.serial.flush()
        return msg["id"]

    def _read_loop(self):
        buf = bytearray()
        while not self.stop_event.is_set():
            if not self.connected:
                if not self._connect():
                    self.stop_event.wait(2.0)
                    continue
                buf.clear()
                # Request state after port reconnect; boot event also triggers resync.
                self.stop_event.wait(2.0)
                try:
                    self.send('get_state', source='usb_reconnect')
                    self.send('get_sensors', source='usb_reconnect')
                except Exception:
                    pass
            try:
                raw = self.serial.readline(FRAME_LIMIT + 1)
                if not raw:
                    continue
                buf.extend(raw)
                if len(buf) > FRAME_LIMIT:
                    LOG.warning('Discarding oversized ESP32 line')
                    buf.clear()
                    continue
                if not buf.endswith(b'\n'):
                    continue
                line = bytes(buf).decode('utf-8', errors='replace').strip()
                buf.clear()
                if not line:
                    continue
                if not line.startswith('{'):
                    LOG.info('[ESP32 LOG] %s', line)
                    continue
                try:
                    packet = json.loads(line)
                except ValueError:
                    LOG.warning('[ESP32 RAW] %s', line)
                    continue
                if isinstance(packet, dict):
                    self.last_received = time.monotonic()
                    self.on_message(packet)
            except (serial.SerialException, OSError) as exc:
                LOG.warning('[UART] USB disconnected: %s', exc)
                with self.write_lock:
                    if self.serial:
                        try: self.serial.close()
                        except Exception: pass
                    self.serial = None
                buf.clear()
                self.stop_event.wait(2.0)
            except Exception:
                LOG.exception('ESP32 packet handler error')

    def close(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=1.5)
        if self.serial:
            self.serial.close()
