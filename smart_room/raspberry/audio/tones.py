"""Synthesized WAV tones (capture done, session end/timeout, fire siren)."""
from __future__ import annotations

import io
from pathlib import Path
import shutil
import subprocess
import tempfile
import wave

import numpy as np

TONE_SR = 16000


def _sine_segment(freq_hz: float, duration_sec: float, amplitude: float = 0.35) -> np.ndarray:
    n = max(1, int(round(TONE_SR * duration_sec)))
    t = np.arange(n, dtype=np.float32) / TONE_SR
    wave_f = amplitude * np.sin(2.0 * np.pi * freq_hz * t)
    fade = min(n // 4, int(round(TONE_SR * 0.01)))
    if fade > 0:
        ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
        wave_f[:fade] *= ramp
        wave_f[-fade:] *= ramp[::-1]
    return wave_f


def _silence_segment(duration_sec: float) -> np.ndarray:
    return np.zeros(max(1, int(round(TONE_SR * duration_sec))), dtype=np.float32)


def _encode_pcm16_wav(samples: np.ndarray) -> bytes:
    pcm = np.clip(np.rint(samples * 32767.0), -32768, 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(TONE_SR)
        f.writeframes(pcm.tobytes())
    return buf.getvalue()


def build_capture_done_beep() -> bytes:
    """Short single confirm beep when user stops speaking and audio is sent."""
    return _encode_pcm16_wav(_sine_segment(880.0, 0.09, amplitude=0.35))


def build_wait_ready_beep() -> bytes:
    """Gentle single pip indicating the assistant is now waiting for wake word."""
    return _encode_pcm16_wav(_sine_segment(587.0, 0.08, amplitude=0.28))


def build_session_end_beep() -> bytes:
    """Two-tone descending beep when stopping listening after timeout/end."""
    samples = np.concatenate([
        _sine_segment(660.0, 0.09, amplitude=0.35),
        _silence_segment(0.04),
        _sine_segment(440.0, 0.13, amplitude=0.35),
    ])
    return _encode_pcm16_wav(samples)


def build_fire_siren_wav() -> bytes:
    """Urgent alternating two-tone fire alarm siren (~1.2s cycle)."""
    cycle = np.concatenate([
        _sine_segment(880.0, 0.28, amplitude=0.75),
        _sine_segment(1180.0, 0.28, amplitude=0.75),
        _sine_segment(880.0, 0.28, amplitude=0.75),
        _sine_segment(1180.0, 0.28, amplitude=0.75),
        _silence_segment(0.08),
    ])
    return _encode_pcm16_wav(cycle)


def play_wav_bytes_blocking(wav_bytes: bytes, sink: str | None = None):
    """Play an in-memory WAV buffer synchronously via paplay/pw-play/aplay."""
    with tempfile.TemporaryDirectory() as tmpdir:
        wav_path = Path(tmpdir) / "tone.wav"
        wav_path.write_bytes(wav_bytes)
        if shutil.which("paplay"):
            cmd = ["paplay"]
            if sink:
                cmd.extend(["-d", sink])
            cmd.append(str(wav_path))
        elif shutil.which("pw-play"):
            cmd = ["pw-play"]
            if sink:
                cmd.extend(["--target", sink])
            cmd.append(str(wav_path))
        else:
            cmd = ["aplay", "-q"]
            if sink:
                cmd.extend(["-D", sink])
            cmd.append(str(wav_path))
        subprocess.run(cmd, check=False)
