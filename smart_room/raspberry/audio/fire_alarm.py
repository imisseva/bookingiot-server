"""Continuous speaker fire alarm service until fire clears."""
from __future__ import annotations

import logging
import threading

from audio.tones import build_fire_siren_wav, play_wav_bytes_blocking

LOG = logging.getLogger(__name__)

FIRE_WARNING_TEXT = "Cảnh báo cháy! Phát hiện có cháy, vui lòng thoát ra ngay!"


class FireAlarmService:
    """Plays a continuous siren + voice warning over the speaker while fire is active."""

    def __init__(
        self,
        settings,
        *,
        stop_event: threading.Event | None = None,
        speak_fn=None,
        play_siren_fn=None,
    ):
        self.settings = settings
        self.stop_event = stop_event or threading.Event()
        self.fire_active = threading.Event()
        self._wakeup = threading.Event()
        self._siren_wav = build_fire_siren_wav()
        self._speak_fn = speak_fn
        self._play_siren_fn = play_siren_fn
        self.thread = threading.Thread(target=self._run, name="fire-alarm", daemon=True)

    def start(self):
        if not getattr(self.settings, "fire_alarm_enabled", True):
            LOG.info("Speaker fire alarm disabled via FIRE_ALARM_ENABLED=false")
            return
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self._wakeup.set()
        if self.thread.is_alive():
            self.thread.join(timeout=3.0)

    def set_fire_detected(self, active: bool):
        """Called by DeviceManager whenever ESP32 reports fire_detected."""
        if active:
            if not self.fire_active.is_set():
                LOG.critical("[FIRE ALARM] Activated! Starting continuous speaker alarm.")
            self.fire_active.set()
            self._wakeup.set()
        else:
            if self.fire_active.is_set():
                LOG.info("[FIRE ALARM] Fire cleared. Stopping speaker alarm.")
            self.fire_active.clear()
            self._wakeup.set()

    def _play_siren(self):
        sink = getattr(self.settings, "voice_audio_sink", None)
        if self._play_siren_fn is not None:
            self._play_siren_fn(self._siren_wav, sink)
        else:
            play_wav_bytes_blocking(self._siren_wav, sink=sink)

    def _speak_warning(self):
        sink = getattr(self.settings, "voice_audio_sink", None)
        if self._speak_fn is not None:
            self._speak_fn(FIRE_WARNING_TEXT, sink)
            return
        from audio.voice_assistant import speak_text_blocking
        speak_text_blocking(FIRE_WARNING_TEXT, sink=sink)

    def _run(self):
        cycle = 0
        while not self.stop_event.is_set():
            if not self.fire_active.is_set():
                cycle = 0
                self._wakeup.wait(timeout=1.0)
                self._wakeup.clear()
                continue

            try:
                self._play_siren()
                cycle += 1
                if self.fire_active.is_set() and not self.stop_event.is_set() and cycle % 2 == 0:
                    self._speak_warning()
            except Exception:
                LOG.exception("[FIRE ALARM] Playback error")
                self.stop_event.wait(0.5)
