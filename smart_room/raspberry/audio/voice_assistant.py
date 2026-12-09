"""Alexa Wake Word + Multi-Turn State Machine (Half-Duplex) + SpaceBook Agent Voice.

State machine:
  WAIT_WAKE -> GREETING -> CAPTURE -> PROCESSING -> RESPONDING -> CAPTURE (follow-up) -> COOLDOWN -> WAIT_WAKE
                                  \\-> (no speech timeout) -> COOLDOWN -> WAIT_WAKE
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
import hashlib
from importlib.metadata import version
import io
import logging
from math import gcd
from pathlib import Path
from queue import Full, Queue
import random
import shutil
import subprocess
import tempfile
from threading import Event, Thread
import time
import wave

import numpy as np

from audio.tones import (
    build_capture_done_beep,
    build_session_end_beep,
    build_wait_ready_beep,
    play_wav_bytes_blocking,
)

LOG = logging.getLogger(__name__)

# ------------------------ AUDIO / DSP CONFIG ------------------------
SR = 16000
CHUNK = 1280                 # 80 ms, openWakeWord-compatible
SILENCE_SECONDS = 1.0        # Trailing silence to finish one command
MIN_CAPTURE_SEC = 1.0        # Minimum capture time after speaking finishes
NO_SPEECH_TIMEOUT = 3.5      # Timeout if user says nothing after greeting
MAX_CAPTURE_SEC = 12.0
POST_SPEAK_COOLDOWN = 0.30   # Wait after speaker stops to avoid room echo
WAKE_COOLDOWN_SEC = 2.0      # Rest duration before allowing next wake detection
FLUSH_CHUNKS_ON_START = 3    # Discard first ~240ms of stale mic buffer after start
MAX_EMPTY_RETRIES = 1        # Max consecutive stt_empty retries before resting
SPEECH_START_CHUNKS = 2      # Consecutive active chunks (160ms) to confirm speech

VOICE_RMS_MIN = 0.0060       # After 120-3900 Hz bandpass
VOICE_NOISE_FACTOR = 2.4

LOW_CUT_HZ = 120.0
HIGH_CUT_HZ = 3900.0
NOISE_REDUCTION = 1.2        # 0 disables spectral suppression
SPECTRAL_FLOOR = 0.15
TARGET_PEAK = 0.70
MAX_GAIN = 6.0

RASPBERRY_DIR = Path(__file__).resolve().parents[1]
RECORDINGS_DIR = RASPBERRY_DIR / "recordings"
TTS_CACHE_DIR = RASPBERRY_DIR / "tts_cache"

WAKE_RESPONSES = [
    "Xin chào",
    "Hello",
    "Chào bạn",
    "Dạ, mình nghe đây",
    "Ơi, có chuyện gì thế?",
    "Mình đây, bạn cần gì nào?",
    "Vâng, xin mời bạn nói",
    "Chào bạn, mình sẵn sàng rồi",
    "Nghe rõ, bạn nói đi",
    "Hello, cần mình giúp gì không?",
]

FOLLOW_UP_PROMPT_TEXT = "Bạn cần mình giúp gì thêm không?"
STT_RETRY_PROMPT_TEXT = "Mình chưa nghe rõ, bạn nói lại được không?"
SERVER_ERROR_PROMPT_TEXT = "Xin lỗi, kết nối máy chủ đang gặp sự cố."


class VoiceState(Enum):
    WAIT_WAKE = auto()
    GREETING = auto()
    CAPTURE = auto()
    PROCESSING = auto()
    RESPONDING = auto()
    COOLDOWN = auto()


class ResponsePicker:
    """Pick a random response without repeating the previous one."""

    def __init__(self, responses: list[str]):
        self.responses = responses
        self._last: str | None = None

    def next(self) -> str:
        if len(self.responses) <= 1:
            return self.responses[0]
        choices = [r for r in self.responses if r != self._last]
        picked = random.choice(choices)
        self._last = picked
        return picked


def _play_audio_file_blocking(audio_path: Path, sink: str | None = None):
    suffix = audio_path.suffix.lower()
    if suffix == ".mp3":
        if shutil.which("mpg123"):
            cmd = ["mpg123", "-q"]
            if sink:
                cmd.extend(["-a", sink])
            cmd.append(str(audio_path))
            subprocess.run(cmd, check=False)
            return
        if shutil.which("ffplay"):
            subprocess.run(
                ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", str(audio_path)],
                check=False,
            )
            return
        if shutil.which("ffmpeg"):
            with tempfile.TemporaryDirectory() as tmpdir:
                wav_path = Path(tmpdir) / "decoded.wav"
                conv = subprocess.run(
                    ["ffmpeg", "-y", "-i", str(audio_path), "-f", "wav", str(wav_path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
                if conv.returncode == 0 and wav_path.is_file():
                    _play_audio_file_blocking(wav_path, sink)
                    return

    if shutil.which("paplay"):
        cmd = ["paplay"]
        if sink:
            cmd.extend(["-d", sink])
        cmd.append(str(audio_path))
    elif shutil.which("pw-play"):
        cmd = ["pw-play"]
        if sink:
            cmd.extend(["--target", sink])
        cmd.append(str(audio_path))
    else:
        cmd = ["aplay", "-q"]
        if sink:
            cmd.extend(["-D", sink])
        cmd.append(str(audio_path))

    subprocess.run(cmd, check=False)


def play_audio_bytes_blocking(audio_bytes: bytes, mime_type: str | None = None, sink: str | None = None):
    """Play raw audio bytes (typically MP3 from SpaceBook TTS) synchronously."""
    ext = ".wav" if mime_type and "wav" in mime_type.lower() else ".mp3"
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir) / f"reply{ext}"
        tmp_path.write_bytes(audio_bytes)
        _play_audio_file_blocking(tmp_path, sink)


def _get_cached_tts_wav(text: str) -> Path | None:
    """Generate and cache a WAV file for the given text using gTTS + ffmpeg."""
    TTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    key = hashlib.md5(text.encode("utf-8")).hexdigest()[:12]
    wav_path = TTS_CACHE_DIR / f"resp_{key}.wav"
    if wav_path.is_file() and wav_path.stat().st_size > 0:
        return wav_path

    mp3_cache = TTS_CACHE_DIR / f"resp_{key}.mp3"
    if mp3_cache.is_file() and mp3_cache.stat().st_size > 0:
        return mp3_cache

    try:
        from gtts import gTTS
        with tempfile.TemporaryDirectory() as tmpdir:
            mp3_path = Path(tmpdir) / "tts.mp3"
            gTTS(text=text, lang="vi").save(str(mp3_path))
            if shutil.which("ffmpeg"):
                conv = subprocess.run(
                    ["ffmpeg", "-y", "-i", str(mp3_path), "-f", "wav", str(wav_path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
                if conv.returncode == 0 and wav_path.is_file():
                    return wav_path
            shutil.copy2(mp3_path, mp3_cache)
            return mp3_cache
    except Exception as exc:
        LOG.warning("gTTS failed ('%s'): %s", text, exc)
        return None


def speak_text_blocking(text: str, sink: str | None = None):
    """Speak text synchronously so the state machine waits until audio finishes."""
    if not text:
        return
    cached_audio = _get_cached_tts_wav(text)
    if cached_audio is not None:
        _play_audio_file_blocking(cached_audio, sink)
        return

    if shutil.which("espeak-ng"):
        subprocess.run(["espeak-ng", "-v", "vi", text], check=False)
        return

    LOG.warning("No TTS backend available for: '%s'", text)


def find_usb_microphone():
    """Find a USB input and return its device index and native sample rate."""
    import sounddevice as sd

    candidates = []
    for idx, dev in enumerate(sd.query_devices()):
        if dev["max_input_channels"] <= 0:
            continue
        name = dev["name"]
        native_rate = int(round(dev["default_samplerate"]))
        priority = 0 if "usb" in name.lower() else 1
        LOG.info("Audio input [%d] %s | default rate: %d Hz", idx, name, native_rate)
        candidates.append((priority, idx, name, native_rate))

    for _, idx, name, native_rate in sorted(candidates):
        try:
            sd.check_input_settings(
                device=idx, samplerate=native_rate, channels=1, dtype="int16"
            )
            LOG.info("Selected microphone [%d] %s (%d Hz -> %d Hz)", idx, name, native_rate, SR)
            return idx, native_rate
        except (sd.PortAudioError, ValueError) as exc:
            LOG.debug("Skipping audio input %s: %s", name, exc)

    raise RuntimeError(
        "No usable microphone found. Check the USB connection and run "
        "'python -m sounddevice' to list devices."
    )


def read_16k(stream, native_chunk: int, native_rate: int):
    """Read one native-rate block and resample it to 16 kHz PCM16."""
    from scipy.signal import resample_poly

    block, overflowed = stream.read(native_chunk)
    audio = np.asarray(block[:, 0], dtype=np.float32) / 32768.0

    if native_rate != SR:
        common = gcd(native_rate, SR)
        audio = resample_poly(audio, SR // common, native_rate // common)

    if len(audio) < CHUNK:
        audio = np.pad(audio, (0, CHUNK - len(audio)))
    elif len(audio) > CHUNK:
        audio = audio[:CHUNK]

    pcm16 = np.clip(np.rint(audio * 32768.0), -32768, 32767).astype(np.int16)
    return np.ascontiguousarray(pcm16), overflowed


def flush_mic_buffer(stream, native_chunk: int, num_chunks: int = FLUSH_CHUNKS_ON_START):
    """Discard stale frames remaining in the hardware/driver input buffer."""
    for _ in range(num_chunks):
        stream.read(native_chunk)


def get_wake_model():
    import openwakeword
    from openwakeword.model import Model

    if version("openwakeword") != "0.4.0":
        raise RuntimeError("This code targets openwakeword==0.4.0")
    model_dir = Path(openwakeword.__file__).resolve().parent / "resources" / "models"
    required = [
        model_dir / "alexa_v0.1.onnx",
        model_dir / "melspectrogram.onnx",
        model_dir / "embedding_model.onnx",
    ]
    missing = [str(p) for p in required if not p.is_file() or p.stat().st_size == 0]
    if missing:
        raise FileNotFoundError("Missing wake-word model files:\n" + "\n".join(missing))

    detector = Model(wakeword_model_paths=[str(required[0])])
    outputs = detector.predict(np.zeros(CHUNK, dtype=np.int16))
    wake_keys = [k for k in outputs if "alexa" in k.lower()]
    if not wake_keys:
        raise RuntimeError(f"Unexpected wake model outputs: {list(outputs)}")
    detector.reset()
    LOG.info("Alexa wake-word model loaded: %s", wake_keys)
    return detector, wake_keys


def to_float32(audio_pcm16: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(audio_pcm16, dtype=np.float32) * (1.0 / 32768.0)


def rms(x: np.ndarray) -> float:
    x = np.asarray(x, dtype=np.float64)
    return float(np.sqrt(np.mean(x * x))) if x.size else 0.0


def _to_pcm16(samples: np.ndarray) -> np.ndarray:
    if np.asarray(samples).dtype == np.int16:
        return np.ascontiguousarray(samples, dtype=np.int16)
    s = np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0)
    return np.rint(s * 32767.0).astype(np.int16)


def encode_wav_bytes(samples: np.ndarray) -> bytes:
    """Encode mono 16k PCM16 samples into an in-memory WAV byte buffer."""
    pcm = _to_pcm16(samples)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(SR)
        f.writeframes(pcm.tobytes())
    return buf.getvalue()


def save_wav(path: Path, samples: np.ndarray):
    """Save mono 16k PCM16 WAV to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encode_wav_bytes(samples))


class VoiceGate:
    """Band-limited energy for END-OF-SPEECH detection."""

    def __init__(self):
        from scipy.signal import butter

        self.sos = butter(
            3, [LOW_CUT_HZ, HIGH_CUT_HZ], btype="bandpass", fs=SR, output="sos"
        )
        self.zi = np.zeros((len(self.sos), 2), dtype=np.float64)

    def reset(self):
        self.zi.fill(0.0)

    def measure(self, pcm16: np.ndarray) -> float:
        from scipy.signal import sosfilt

        x = to_float32(pcm16).astype(np.float64)
        band, self.zi = sosfilt(self.sos, x, zi=self.zi)
        return rms(band)


def calibrate_noise(
    stream,
    voice_gate: VoiceGate,
    native_chunk: int,
    native_rate: int,
    *,
    rms_min: float = VOICE_RMS_MIN,
    noise_factor: float = VOICE_NOISE_FACTOR,
):
    """Record 0.8 seconds of silence, return raw reference noise and VAD gate."""
    LOG.info("[CALIBRATION] Keep quiet for 0.8 seconds...")
    chunks, levels = [], []
    for _ in range(10):
        pcm, overflowed = read_16k(stream, native_chunk, native_rate)
        if overflowed:
            LOG.warning("Audio overflow during calibration")
        chunks.append(pcm.copy())
        levels.append(voice_gate.measure(pcm))
    base = float(np.median(levels))
    threshold = max(rms_min, base * noise_factor)
    LOG.info("[CALIBRATION] noise_rms=%.5f, voice_gate=%.5f", base, threshold)
    if base > 0.008:
        LOG.warning("High background energy; room may be noisy")
    return np.concatenate(chunks), threshold


class AudioCleaner:
    """Precompute noise PSD from calibration; clean captured utterances."""

    def __init__(self, noise_pcm16: np.ndarray):
        from scipy.signal import butter, sosfiltfilt, stft

        self.sos = butter(
            3, [LOW_CUT_HZ, HIGH_CUT_HZ], btype="bandpass", fs=SR, output="sos"
        )
        calibration = to_float32(noise_pcm16)
        calibration = calibration - np.mean(calibration, dtype=np.float64)
        filtered = sosfiltfilt(self.sos, calibration).astype(np.float32)
        _, _, spectrum = stft(
            filtered, fs=SR, nperseg=512, noverlap=384, boundary="zeros", padded=True
        )
        self.noise_power = np.maximum(
            np.median(np.abs(spectrum) ** 2, axis=1).astype(np.float32), 1e-12
        )

    def process(self, pcm16: np.ndarray):
        from scipy.ndimage import uniform_filter
        from scipy.signal import istft, sosfiltfilt, stft

        raw = to_float32(pcm16)
        dc_offset = float(np.mean(raw, dtype=np.float64))
        x = raw - dc_offset
        x = sosfiltfilt(self.sos, x).astype(np.float32)

        if NOISE_REDUCTION > 0:
            _, _, spec = stft(
                x, fs=SR, nperseg=512, noverlap=384, boundary="zeros", padded=True
            )
            power = np.abs(spec).astype(np.float32) ** 2
            smooth_power = uniform_filter(power, size=(3, 5), mode="nearest")
            mask = 1.0 - (
                NOISE_REDUCTION
                * self.noise_power[:, None]
                / np.maximum(smooth_power, 1e-12)
            )
            mask = np.clip(mask, SPECTRAL_FLOOR, 1.0)
            mask = uniform_filter(mask, size=(3, 3), mode="nearest")
            _, cleaned = istft(
                spec * mask,
                fs=SR,
                nperseg=512,
                noverlap=384,
                input_onesided=True,
                boundary=True,
            )
            x = np.asarray(cleaned[: len(raw)], dtype=np.float32)
            if len(x) < len(raw):
                x = np.pad(x, (0, len(raw) - len(x)))

        peak_before_gain = float(np.max(np.abs(x)))
        gain = (
            min(MAX_GAIN, TARGET_PEAK / peak_before_gain)
            if peak_before_gain > 0.003
            else 1.0
        )
        x = np.clip(x * gain, -0.98, 0.98)
        x = np.ascontiguousarray(x, dtype=np.float32)
        return x, dc_offset, gain


def _save_worker(tasks: Queue):
    """Background worker: persist raw & clean WAV files without blocking."""
    while True:
        task = tasks.get()
        try:
            if task is None:
                return
            seq, raw_pcm16, clean_float = task
            raw_path = RECORDINGS_DIR / f"command_{seq:04d}_raw.wav"
            clean_path = RECORDINGS_DIR / f"command_{seq:04d}_clean.wav"
            save_wav(raw_path, raw_pcm16)
            save_wav(clean_path, clean_float)
            LOG.info("[SAVED #%d] %s & %s", seq, raw_path.name, clean_path.name)
        except Exception:
            LOG.exception("Failed saving voice recording")
        finally:
            tasks.task_done()


@dataclass
class VoiceSessionContext:
    """Mutable per-wake-session state for multi-turn conversation."""

    seq: int = 0
    turn_count: int = 0
    empty_retries: int = 0
    follow_up: bool = False
    chunks: list[np.ndarray] | None = None
    captured_chunks: int = 0
    silence: float = 0.0
    heard_speech: bool = False
    speech_streak: int = 0
    pending_audio: np.ndarray | None = None
    pending_reply: object | None = None

    def reset_capture(self, *, follow_up: bool):
        self.follow_up = follow_up
        self.chunks = []
        self.captured_chunks = 0
        self.silence = 0.0
        self.heard_speech = False
        self.speech_streak = 0
        self.pending_audio = None


class VoiceAssistantService:
    """Background service running wake word, half-duplex capture, and SpaceBook Voice."""

    def __init__(
        self,
        settings,
        agent_client,
        *,
        stop_event: Event | None = None,
        fire_active: Event | None = None,
    ):
        self.settings = settings
        self.agent_client = agent_client
        self.stop_event = stop_event or Event()
        self.fire_active = fire_active
        self.thread = Thread(target=self._run, name="voice-assistant", daemon=True)
        self.state = VoiceState.WAIT_WAKE
        self.picker = ResponsePicker(WAKE_RESPONSES)
        self.save_queue: Queue = Queue(maxsize=8)
        self._save_worker_thread: Thread | None = None
        self._capture_done_beep = build_capture_done_beep()
        self._session_end_beep = build_session_end_beep()
        self._wait_ready_beep = build_wait_ready_beep()

    def start(self):
        if not getattr(self.settings, "voice_enabled", True):
            LOG.info("Voice assistant disabled via VOICE_ENABLED=false")
            return
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread.is_alive():
            self.thread.join(timeout=5.0)
        if self._save_worker_thread is not None and self._save_worker_thread.is_alive():
            try:
                self.save_queue.put(None, timeout=1.0)
            except Full:
                pass
            self._save_worker_thread.join(timeout=3.0)

    def _play_reply_audio(self, reply):
        sink = getattr(self.settings, "voice_audio_sink", None)
        if getattr(reply, "audio_bytes", None):
            play_audio_bytes_blocking(reply.audio_bytes, reply.audio_mime_type, sink=sink)
        elif getattr(reply, "reply_text", ""):
            speak_text_blocking(reply.reply_text, sink=sink)

    def _enqueue_save(self, seq: int, raw_pcm16: np.ndarray, clean_float: np.ndarray):
        if not getattr(self.settings, "voice_save_recordings", True):
            return
        try:
            self.save_queue.put_nowait((seq, raw_pcm16, clean_float))
        except Full:
            LOG.warning("Voice recording save queue full; skipping disk save")

    def _run(self):
        try:
            import sounddevice as sd

            mic_id, mic_rate = find_usb_microphone()
            native_chunk = int(round(mic_rate * CHUNK / SR))
            detector, wake_keys = get_wake_model()
            voice_gate = VoiceGate()
        except Exception as exc:
            LOG.warning("Voice assistant unavailable (%s); continuing without voice", exc)
            return

        if getattr(self.settings, "voice_save_recordings", True):
            self._save_worker_thread = Thread(
                target=_save_worker, args=(self.save_queue,), name="voice-save", daemon=True
            )
            self._save_worker_thread.start()

        try:
            with sd.InputStream(
                device=mic_id,
                samplerate=mic_rate,
                channels=1,
                dtype="int16",
                blocksize=native_chunk,
            ) as mic:
                noise_pcm16, speech_gate = calibrate_noise(
                    mic,
                    voice_gate,
                    native_chunk,
                    mic_rate,
                    rms_min=float(getattr(self.settings, "voice_rms_min", VOICE_RMS_MIN)),
                    noise_factor=float(getattr(self.settings, "voice_noise_factor", VOICE_NOISE_FACTOR)),
                )
                cleaner = AudioCleaner(noise_pcm16)
                detector.reset()
                LOG.info("[VOICE READY] Say 'Alexa' to start conversation")
                self._run_loop(
                    mic=mic,
                    native_chunk=native_chunk,
                    mic_rate=mic_rate,
                    detector=detector,
                    wake_keys=wake_keys,
                    voice_gate=voice_gate,
                    speech_gate=speech_gate,
                    cleaner=cleaner,
                )
        except Exception:
            LOG.exception("Voice assistant loop crashed")

    def _run_loop(
        self,
        *,
        mic,
        native_chunk: int,
        mic_rate: int,
        detector,
        wake_keys: list[str],
        voice_gate: VoiceGate,
        speech_gate: float,
        cleaner: AudioCleaner,
        read_fn=read_16k,
        flush_fn=flush_mic_buffer,
        speak_fn=speak_text_blocking,
        play_reply_fn=None,
        play_beep_fn=play_wav_bytes_blocking,
        sleep_fn=time.sleep,
        monotonic_fn=time.monotonic,
    ):
        """Core multi-turn state machine loop (supports dependency injection for tests)."""
        if play_reply_fn is None:
            play_reply_fn = self._play_reply_audio

        wake_threshold = float(getattr(self.settings, "voice_wake_threshold", 0.20))
        follow_up_timeout = float(getattr(self.settings, "voice_follow_up_timeout", 4.0))
        follow_up_prompt = bool(getattr(self.settings, "voice_follow_up_prompt", False))
        max_turns = int(getattr(self.settings, "voice_max_turns", 10))
        sink = getattr(self.settings, "voice_audio_sink", None)

        ctx = VoiceSessionContext()
        cooldown_until = 0.0
        wait_notified = False
        last_status = monotonic_fn()
        wake_peak = 0.0
        mic_running = True

        def pause_mic():
            nonlocal mic_running
            if mic_running:
                mic.stop()
                mic_running = False

        def resume_mic():
            nonlocal mic_running
            if not mic_running:
                mic.start()
                flush_fn(mic, native_chunk)
                mic_running = True
            voice_gate.reset()
            detector.reset()

        while not self.stop_event.is_set():
            # Pause voice assistant while fire alarm is sounding on the speaker
            if self.fire_active is not None and self.fire_active.is_set():
                pause_mic()
                ctx.chunks = []
                ctx.pending_audio = None
                ctx.pending_reply = None
                self.state = VoiceState.WAIT_WAKE
                sleep_fn(0.2)
                continue

            # ---------------- STATE: GREETING ----------------
            if self.state == VoiceState.GREETING:
                greeting = self.picker.next()
                LOG.info("[VOICE #%d GREETING] '%s'", ctx.seq, greeting)
                pause_mic()
                try:
                    speak_fn(greeting, sink)
                    sleep_fn(POST_SPEAK_COOLDOWN)
                finally:
                    if not self.stop_event.is_set():
                        resume_mic()

                ctx.turn_count = 0
                ctx.empty_retries = 0
                ctx.reset_capture(follow_up=False)
                self.state = VoiceState.CAPTURE
                LOG.info("[VOICE #%d CAPTURE] Listening for command...", ctx.seq)
                continue

            # ---------------- STATE: PROCESSING ----------------
            if self.state == VoiceState.PROCESSING:
                pause_mic()
                play_beep_fn(self._capture_done_beep, sink)
                raw_audio = ctx.pending_audio
                ctx.pending_audio = None
                try:
                    clean_audio, _, _ = cleaner.process(raw_audio)
                    self._enqueue_save(ctx.seq, raw_audio, clean_audio)
                    wav_bytes = encode_wav_bytes(clean_audio)
                    LOG.info(
                        "[VOICE #%d PROCESSING] Uploading %.2fs (%d bytes) to SpaceBook...",
                        ctx.seq,
                        len(raw_audio) / SR,
                        len(wav_bytes),
                    )
                    reply = self.agent_client.send_voice(
                        wav_bytes, filename=f"command_{ctx.seq:04d}.wav"
                    )
                    LOG.info(
                        "[VOICE #%d REPLY] action=%s transcript=%r reply=%r",
                        ctx.seq,
                        reply.action,
                        reply.transcript,
                        reply.reply_text,
                    )
                    ctx.pending_reply = reply
                    self.state = VoiceState.RESPONDING
                except Exception as exc:
                    LOG.error("[VOICE #%d ERROR] Server call failed: %s", ctx.seq, exc)
                    speak_fn(SERVER_ERROR_PROMPT_TEXT, sink)
                    sleep_fn(POST_SPEAK_COOLDOWN)
                    self.state = VoiceState.COOLDOWN
                continue

            # ---------------- STATE: RESPONDING ----------------
            if self.state == VoiceState.RESPONDING:
                reply = ctx.pending_reply
                ctx.pending_reply = None
                pause_mic()

                if reply is not None and reply.action == "stt_empty":
                    ctx.empty_retries += 1
                    if ctx.empty_retries <= MAX_EMPTY_RETRIES:
                        if getattr(reply, "audio_bytes", None) or getattr(reply, "reply_text", ""):
                            play_reply_fn(reply)
                        else:
                            speak_fn(STT_RETRY_PROMPT_TEXT, sink)
                        sleep_fn(POST_SPEAK_COOLDOWN)
                        if not self.stop_event.is_set():
                            resume_mic()
                        ctx.reset_capture(follow_up=True)
                        self.state = VoiceState.CAPTURE
                        LOG.info("[VOICE #%d RETRY] Listening again without wake word...", ctx.seq)
                        continue
                    LOG.info("[VOICE #%d] Max empty STT retries reached; resting.", ctx.seq)
                    self.state = VoiceState.COOLDOWN
                    continue

                if reply is not None:
                    play_reply_fn(reply)

                ctx.turn_count += 1
                ctx.empty_retries = 0
                if ctx.turn_count < max_turns:
                    reply_text = (getattr(reply, "reply_text", "") or "").strip()
                    if follow_up_prompt and not reply_text.endswith("?"):
                        speak_fn(FOLLOW_UP_PROMPT_TEXT, sink)
                    sleep_fn(POST_SPEAK_COOLDOWN)
                    if not self.stop_event.is_set():
                        resume_mic()
                    ctx.reset_capture(follow_up=True)
                    self.state = VoiceState.CAPTURE
                    LOG.info(
                        "[VOICE #%d FOLLOW-UP %d/%d] Listening without wake word...",
                        ctx.seq,
                        ctx.turn_count,
                        max_turns,
                    )
                else:
                    LOG.info("[VOICE #%d] Max turns (%d) reached; resting.", ctx.seq, max_turns)
                    play_beep_fn(self._session_end_beep, sink)
                    self.state = VoiceState.COOLDOWN
                continue

            # ---------------- STATE: COOLDOWN ----------------
            if self.state == VoiceState.COOLDOWN:
                if not self.stop_event.is_set():
                    resume_mic()
                cooldown_until = monotonic_fn() + WAKE_COOLDOWN_SEC
                wait_notified = False
                last_status = monotonic_fn()
                wake_peak = 0.0
                self.state = VoiceState.WAIT_WAKE
                LOG.info("[VOICE COOLDOWN] Resting %.1fs before next wake", WAKE_COOLDOWN_SEC)
                continue

            # Announce active WAIT_WAKE once on startup and once after each cooldown
            if (
                self.state == VoiceState.WAIT_WAKE
                and not wait_notified
                and monotonic_fn() >= cooldown_until
            ):
                pause_mic()
                play_beep_fn(self._wait_ready_beep, sink)
                sleep_fn(POST_SPEAK_COOLDOWN)
                if not self.stop_event.is_set():
                    resume_mic()
                wait_notified = True
                LOG.info("[VOICE WAIT_WAKE] Ready and listening for 'Alexa'")

            # Read audio only in WAIT_WAKE / CAPTURE
            pcm, overflowed = read_fn(mic, native_chunk, mic_rate)
            if overflowed:
                LOG.warning("Microphone audio overflow")
            level = voice_gate.measure(pcm)
            now = monotonic_fn()

            # ---------------- STATE: WAIT_WAKE ----------------
            if self.state == VoiceState.WAIT_WAKE:
                if now < cooldown_until:
                    continue

                prediction = detector.predict(pcm)
                score = max(float(prediction[k]) for k in wake_keys)
                wake_peak = max(score, wake_peak)

                if now - last_status >= 2.0:
                    LOG.debug(
                        "[WAKE] peak=%.3f threshold=%.2f voice_rms=%.4f",
                        wake_peak,
                        wake_threshold,
                        level,
                    )
                    last_status, wake_peak = now, 0.0

                if score >= wake_threshold:
                    ctx.seq += 1
                    LOG.info("[WAKE #%d] Alexa detected (score=%.3f)", ctx.seq, score)
                    detector.reset()
                    self.state = VoiceState.GREETING
                continue

            # ---------------- STATE: CAPTURE ----------------
            if self.state == VoiceState.CAPTURE:
                if ctx.chunks is None:
                    ctx.chunks = []
                ctx.chunks.append(pcm.copy())
                ctx.captured_chunks += 1
                elapsed = ctx.captured_chunks * CHUNK / SR

                if level >= speech_gate:
                    ctx.speech_streak += 1
                    if ctx.speech_streak >= SPEECH_START_CHUNKS:
                        ctx.heard_speech = True
                        ctx.silence = 0.0
                else:
                    ctx.speech_streak = 0
                    ctx.silence += CHUNK / SR

                timeout_sec = follow_up_timeout if ctx.follow_up else NO_SPEECH_TIMEOUT
                finished = (
                    (ctx.elapsed_ready(elapsed) and ctx.heard_speech and ctx.silence >= SILENCE_SECONDS)
                    or (not ctx.heard_speech and elapsed >= timeout_sec)
                    or elapsed >= MAX_CAPTURE_SEC
                )
                if not finished:
                    continue

                if ctx.heard_speech and ctx.chunks:
                    ctx.pending_audio = np.concatenate(ctx.chunks)
                    ctx.chunks = []
                    self.state = VoiceState.PROCESSING
                else:
                    LOG.info(
                        "[VOICE #%d] No speech detected (%s); returning to WAIT_WAKE.",
                        ctx.seq,
                        "follow-up" if ctx.follow_up else "initial",
                    )
                    ctx.chunks = []
                    pause_mic()
                    play_beep_fn(self._session_end_beep, sink)
                    self.state = VoiceState.COOLDOWN


def _elapsed_ready(self: VoiceSessionContext, elapsed: float) -> bool:
    return elapsed >= MIN_CAPTURE_SEC


VoiceSessionContext.elapsed_ready = _elapsed_ready
