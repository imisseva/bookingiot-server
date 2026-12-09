"""Alexa 0.4.0 Wake Word + State Machine (Half-Duplex) + Cooldown & Buffer Flush.

Raspberry Pi 5, USB microphone with automatic sample-rate detection and resampling.
- State machine: WAIT_WAKE -> SPEAKING (mic stopped) -> CAPTURE -> COOLDOWN -> WAIT_WAKE
- No on-device STT (saves raw & cleaned WAV for downstream processing).
- Randomized wake-word responses with local WAV caching.
- Flushes mic buffer on restart and enforces cooldown to prevent re-triggering.
"""
from __future__ import annotations

from enum import Enum, auto
import hashlib
from importlib.metadata import version
from math import gcd
from pathlib import Path
from queue import Full, Queue
import random
import shutil
import subprocess
import tempfile
from threading import Thread
import time
import traceback
import wave

import numpy as np
import sounddevice as sd
import openwakeword
from openwakeword.model import Model
from scipy.ndimage import uniform_filter
from scipy.signal import butter, istft, resample_poly, sosfilt, sosfiltfilt, stft

# ------------------------ CONFIG ------------------------
SR = 16000
CHUNK = 1280                 # 80 ms, openWakeWord-compatible
WAKE_THRESHOLD = 0.20
SILENCE_SECONDS = 1.2        # Trailing silence to finish one command
MIN_CAPTURE_SEC = 1.0        # Minimum capture time after speaking finishes
NO_SPEECH_TIMEOUT = 3.5      # Timeout if user says nothing after greeting
MAX_CAPTURE_SEC = 12.0
POST_SPEAK_COOLDOWN = 0.30   # Wait after speaker stops to avoid room echo
WAKE_COOLDOWN_SEC = 2.0      # Rest duration before allowing next wake detection
FLUSH_CHUNKS_ON_START = 3    # Discard first ~240ms of stale mic buffer after start

VOICE_RMS_MIN = 0.0035       # After 90-3900 Hz bandpass
VOICE_NOISE_FACTOR = 1.8

# Audio cleanup settings (for saved clean WAV)
LOW_CUT_HZ = 90.0
HIGH_CUT_HZ = 3900.0
NOISE_REDUCTION = 1.0        # 0 disables spectral suppression
SPECTRAL_FLOOR = 0.22
TARGET_PEAK = 0.70
MAX_GAIN = 12.0

PROJECT_DIR = (
    Path(__file__).resolve().parent
    if "__file__" in globals()
    else Path.cwd()
)
RECORDINGS_DIR = PROJECT_DIR / "recordings"
TTS_CACHE_DIR = PROJECT_DIR / "tts_cache"

# Optional Bluetooth/ALSA/Pulse/PipeWire sink override; keep None for default.
AUDIO_SINK: str | None = None

# Bộ câu trả lời khi nhận diện được wake word
WAKE_RESPONSES = [
    "Xin chào",
    "Hello , bạn cần gí giúp vậy",
    "Chào bạn",
    "Dạ, mình nghe đây",
    "Ơi, có chuyện gì thế?",
    "Mình đây, bạn cần gì nào?",
    "Vâng, xin mời bạn nói",
    "Chào bạn, mình sẵn sàng rồi",
    "Nghe rõ, bạn nói đi",
    "Hello, cần mình giúp gì không?",
]


class State(Enum):
    WAIT_WAKE = auto()
    SPEAKING = auto()
    CAPTURE = auto()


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
    elif shutil.which("mpg123") and audio_path.suffix.lower() == ".mp3":
        cmd = ["mpg123", "-q"]
        if sink:
            cmd.extend(["-a", sink])
        cmd.append(str(audio_path))
    else:
        cmd = ["aplay", "-q"]
        if sink:
            cmd.extend(["-D", sink])
        cmd.append(str(audio_path))

    subprocess.run(cmd, check=False)


def _get_cached_tts_wav(text: str) -> Path | None:
    """Generate and cache a WAV file for the given text using gTTS + ffmpeg."""
    TTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    key = hashlib.md5(text.encode("utf-8")).hexdigest()[:12]
    wav_path = TTS_CACHE_DIR / f"resp_{key}.wav"
    if wav_path.is_file() and wav_path.stat().st_size > 0:
        return wav_path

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
            mp3_cache = TTS_CACHE_DIR / f"resp_{key}.mp3"
            shutil.copy2(mp3_path, mp3_cache)
            return mp3_cache
    except Exception as exc:
        print(f"[WARN] gTTS failed ('{text}'): {exc}", flush=True)
        return None


def speak_text_blocking(text: str, sink: str | None = AUDIO_SINK):
    """Speak text synchronously so the state machine waits until audio finishes."""
    cached_audio = _get_cached_tts_wav(text)
    if cached_audio is not None:
        _play_audio_file_blocking(cached_audio, sink)
        return

    if shutil.which("espeak-ng"):
        subprocess.run(["espeak-ng", "-v", "vi", text], check=False)
        return

    print(f"[WARN] No TTS backend available for: '{text}'", flush=True)


def find_usb_microphone():
    """Find a USB input and return its device index and native sample rate."""
    print("\nAvailable microphone devices:")
    candidates = []

    for idx, dev in enumerate(sd.query_devices()):
        if dev["max_input_channels"] <= 0:
            continue
        name = dev["name"]
        native_rate = int(round(dev["default_samplerate"]))
        priority = 0 if "usb" in name.lower() else 1
        print(f"  [{idx}] {name} | default rate: {native_rate} Hz")
        candidates.append((priority, idx, name, native_rate))

    for _, idx, name, native_rate in sorted(candidates):
        try:
            sd.check_input_settings(
                device=idx, samplerate=native_rate,
                channels=1, dtype="int16"
            )
            print(f"\n[OK] Selected microphone: [{idx}] {name}")
            print(f"[OK] Hardware rate: {native_rate} Hz -> internal rate: {SR} Hz")
            return idx, native_rate
        except (sd.PortAudioError, ValueError) as exc:
            print(f"[SKIP] {name}: {exc}")

    raise RuntimeError(
        "No usable microphone found. Check the USB connection and run "
        "'python -m sounddevice' to list devices."
    )


def read_16k(stream, native_chunk, native_rate):
    """Read one native-rate block and resample it to 16 kHz PCM16."""
    block, overflowed = stream.read(native_chunk)
    audio = np.asarray(block[:, 0], dtype=np.float32) / 32768.0

    if native_rate != SR:
        common = gcd(native_rate, SR)
        audio = resample_poly(
            audio, SR // common, native_rate // common
        )

    if len(audio) < CHUNK:
        audio = np.pad(audio, (0, CHUNK - len(audio)))
    elif len(audio) > CHUNK:
        audio = audio[:CHUNK]

    pcm16 = np.clip(
        np.rint(audio * 32768.0), -32768, 32767
    ).astype(np.int16)
    return np.ascontiguousarray(pcm16), overflowed


def flush_mic_buffer(stream, native_chunk: int, num_chunks: int = FLUSH_CHUNKS_ON_START):
    """Discard stale frames remaining in the hardware/driver input buffer."""
    for _ in range(num_chunks):
        stream.read(native_chunk)


def get_wake_model():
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
    print("[OK] Alexa model loaded:", wake_keys)
    return detector, wake_keys


def to_float32(audio_pcm16: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(audio_pcm16, dtype=np.float32) * (1.0 / 32768.0)


def rms(x: np.ndarray) -> float:
    x = np.asarray(x, dtype=np.float64)
    return float(np.sqrt(np.mean(x * x))) if x.size else 0.0


def signal_stats(x: np.ndarray) -> str:
    return f"rms={rms(x):.5f}, peak={np.max(np.abs(x)):.5f}"


def save_wav(path: Path, samples: np.ndarray):
    """Always save mono 16k PCM16 WAV."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if np.asarray(samples).dtype == np.int16:
        pcm = np.ascontiguousarray(samples, dtype=np.int16)
    else:
        s = np.clip(np.asarray(samples, dtype=np.float32), -1.0, 1.0)
        pcm = np.rint(s * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(SR)
        f.writeframes(pcm.tobytes())


class VoiceGate:
    """Band-limited energy for END-OF-SPEECH detection."""

    def __init__(self):
        self.sos = butter(
            3, [LOW_CUT_HZ, HIGH_CUT_HZ],
            btype="bandpass", fs=SR, output="sos"
        )
        self.zi = np.zeros((len(self.sos), 2), dtype=np.float64)

    def reset(self):
        self.zi.fill(0.0)

    def measure(self, pcm16: np.ndarray) -> float:
        x = to_float32(pcm16).astype(np.float64)
        band, self.zi = sosfilt(self.sos, x, zi=self.zi)
        return rms(band)


def calibrate_noise(stream, voice_gate: VoiceGate, native_chunk, native_rate):
    """Record 0.8 seconds of silence, return raw reference noise and VAD gate."""
    print("\n[CALIBRATION] Keep quiet for 0.8 seconds...")
    chunks, levels = [], []
    for _ in range(10):
        pcm, overflowed = read_16k(stream, native_chunk, native_rate)
        if overflowed:
            print("[WARN] Audio overflow during calibration")
        chunks.append(pcm.copy())
        levels.append(voice_gate.measure(pcm))
    base = float(np.median(levels))
    threshold = max(VOICE_RMS_MIN, base * VOICE_NOISE_FACTOR)
    print(
        f"[CALIBRATION] band_limited_noise_rms={base:.5f}, "
        f"voice_gate={threshold:.5f}"
    )
    if base > 0.008:
        print("[WARN] High background energy; try calibrating in quiet room")
    return np.concatenate(chunks), threshold


class AudioCleaner:
    """Precompute noise PSD from calibration; clean captured utterances."""

    def __init__(self, noise_pcm16: np.ndarray):
        self.sos = butter(
            3, [LOW_CUT_HZ, HIGH_CUT_HZ],
            btype="bandpass", fs=SR, output="sos"
        )
        calibration = to_float32(noise_pcm16)
        calibration = calibration - np.mean(calibration, dtype=np.float64)
        filtered = sosfiltfilt(self.sos, calibration).astype(np.float32)
        _, _, spectrum = stft(
            filtered, fs=SR, nperseg=512,
            noverlap=384, boundary="zeros", padded=True
        )
        self.noise_power = np.maximum(
            np.median(np.abs(spectrum) ** 2, axis=1).astype(np.float32),
            1e-12
        )

    def process(self, pcm16: np.ndarray):
        raw = to_float32(pcm16)
        dc_offset = float(np.mean(raw, dtype=np.float64))
        x = raw - dc_offset
        x = sosfiltfilt(self.sos, x).astype(np.float32)

        if NOISE_REDUCTION > 0:
            _, _, spec = stft(
                x, fs=SR, nperseg=512,
                noverlap=384, boundary="zeros", padded=True
            )
            power = np.abs(spec).astype(np.float32) ** 2
            smooth_power = uniform_filter(power, size=(3, 5), mode="nearest")
            mask = 1.0 - (
                NOISE_REDUCTION * self.noise_power[:, None]
                / np.maximum(smooth_power, 1e-12)
            )
            mask = np.clip(mask, SPECTRAL_FLOOR, 1.0)
            mask = uniform_filter(mask, size=(3, 3), mode="nearest")
            _, cleaned = istft(
                spec * mask, fs=SR, nperseg=512,
                noverlap=384, input_onesided=True, boundary=True
            )
            x = np.asarray(cleaned[:len(raw)], dtype=np.float32)
            if len(x) < len(raw):
                x = np.pad(x, (0, len(raw) - len(x)))

        peak_before_gain = float(np.max(np.abs(x)))
        gain = (
            min(MAX_GAIN, TARGET_PEAK / peak_before_gain)
            if peak_before_gain > 0.003 else 1.0
        )
        x = np.clip(x * gain, -0.98, 0.98)
        x = np.ascontiguousarray(x, dtype=np.float32)
        return x, dc_offset, gain


def save_worker(tasks: Queue, cleaner: AudioCleaner):
    """Background worker: clean audio and save WAV files without blocking mic."""
    while True:
        task = tasks.get()
        try:
            if task is None:
                return
            seq, pcm16 = task
            raw = to_float32(pcm16)
            clean, dc, gain = cleaner.process(pcm16)

            raw_path = RECORDINGS_DIR / f"command_{seq:04d}_raw.wav"
            clean_path = RECORDINGS_DIR / f"command_{seq:04d}_clean.wav"
            save_wav(raw_path, pcm16)
            save_wav(clean_path, clean)

            print(f"\n[SAVED #{seq}] dc={dc:+.5f}, gain={gain:.2f}x", flush=True)
            print(f"[RAW   #{seq}] {signal_stats(raw)} -> {raw_path}", flush=True)
            print(f"[CLEAN #{seq}] {signal_stats(clean)} -> {clean_path}\n", flush=True)
        except Exception:
            traceback.print_exc()
        finally:
            tasks.task_done()


def main():
    print("=" * 60)
    print("ALEXA WAKE WORD | STATE MACHINE (HALF-DUPLEX) | NO LOCAL STT")
    print("=" * 60)
    print(f"Alexa threshold={WAKE_THRESHOLD:.2f}; chunk={CHUNK/SR:.2f}s")
    print(f"Wake cooldown={WAKE_COOLDOWN_SEC:.1f}s; WAV output: {RECORDINGS_DIR}")
    print(f"Responses loaded: {len(WAKE_RESPONSES)}")

    mic_id, mic_rate = find_usb_microphone()
    native_chunk = int(round(mic_rate * CHUNK / SR))
    detector, wake_keys = get_wake_model()
    voice_gate = VoiceGate()
    picker = ResponsePicker(WAKE_RESPONSES)

    tasks: Queue = Queue(maxsize=5)
    worker = None
    state = State.WAIT_WAKE

    chunks: list[np.ndarray] = []
    silence = 0.0
    heard_speech = False
    seq = 0
    last_status = time.monotonic()
    wake_peak = 0.0
    captured_chunks = 0
    cooldown_until = 0.0

    try:
        with sd.InputStream(
            device=mic_id, samplerate=mic_rate, channels=1,
            dtype="int16", blocksize=native_chunk
        ) as mic:
            noise_pcm16, speech_gate = calibrate_noise(
                mic, voice_gate, native_chunk, mic_rate
            )
            cleaner = AudioCleaner(noise_pcm16)
            worker = Thread(
                target=save_worker,
                args=(tasks, cleaner), daemon=True
            )
            worker.start()
            detector.reset()
            print("\n[READY] Say 'Alexa' and wait for response. Ctrl+C to stop.\n")

            while True:
                # ---------------- STATE: SPEAKING ----------------
                if state == State.SPEAKING:
                    response_text = picker.next()
                    print(f"[SPEAKING #{seq}] -> '{response_text}' (mic muted)", flush=True)

                    mic.stop()
                    try:
                        speak_text_blocking(response_text, AUDIO_SINK)
                        time.sleep(POST_SPEAK_COOLDOWN)
                    finally:
                        mic.start()
                        flush_mic_buffer(mic, native_chunk)

                    chunks = []
                    captured_chunks = 0
                    silence = 0.0
                    heard_speech = False
                    voice_gate.reset()
                    detector.reset()
                    state = State.CAPTURE
                    print(f"[CAPTURE #{seq}] Listening for command...", flush=True)
                    continue

                # Read audio only when NOT speaking
                pcm, overflowed = read_16k(mic, native_chunk, mic_rate)
                if overflowed:
                    print("[WARN] Microphone audio overflow", flush=True)
                level = voice_gate.measure(pcm)
                now = time.monotonic()

                # ---------------- STATE: WAIT_WAKE ----------------
                if state == State.WAIT_WAKE:
                    if now < cooldown_until:
                        continue

                    prediction = detector.predict(pcm)
                    score = max(float(prediction[k]) for k in wake_keys)
                    wake_peak = max(score, wake_peak)

                    if now - last_status >= 2.0:
                        print(
                            f"[WAKE] peak={wake_peak:.3f}, "
                            f"threshold={WAKE_THRESHOLD:.2f}, "
                            f"voice_rms={level:.4f}", flush=True
                        )
                        last_status, wake_peak = now, 0.0

                    if score >= WAKE_THRESHOLD:
                        seq += 1
                        print(f"\n[WAKE #{seq}] Alexa detected ({score:.3f})", flush=True)
                        detector.reset()
                        state = State.SPEAKING
                    continue

                # ---------------- STATE: CAPTURE ----------------
                if state == State.CAPTURE:
                    chunks.append(pcm.copy())
                    captured_chunks += 1
                    elapsed = captured_chunks * CHUNK / SR

                    if level >= speech_gate:
                        heard_speech = True
                        silence = 0.0
                    else:
                        silence += CHUNK / SR

                    finished = (
                        (elapsed >= MIN_CAPTURE_SEC and heard_speech and silence >= SILENCE_SECONDS)
                        or (not heard_speech and elapsed >= NO_SPEECH_TIMEOUT)
                        or elapsed >= MAX_CAPTURE_SEC
                    )
                    if not finished:
                        continue

                    if heard_speech and chunks:
                        all_audio = np.concatenate(chunks)
                        print(
                            f"[END #{seq}] captured={len(all_audio)/SR:.2f}s; saving...",
                            flush=True
                        )
                        try:
                            tasks.put_nowait((seq, all_audio))
                        except Full:
                            print("[WARN] Save queue full; audio dropped", flush=True)
                    else:
                        print(f"[END #{seq}] No speech detected after greeting.", flush=True)

                    chunks = []
                    detector.reset()
                    voice_gate.reset()
                    cooldown_until = time.monotonic() + WAKE_COOLDOWN_SEC
                    print(
                        f"[COOLDOWN] Resting {WAKE_COOLDOWN_SEC:.1f}s before next wake...",
                        flush=True
                    )
                    state = State.WAIT_WAKE
                    last_status, wake_peak = now, 0.0

    except KeyboardInterrupt:
        print("\nStopping...", flush=True)
    finally:
        if worker is not None:
            try:
                tasks.put(None, timeout=2.0)
            except Full:
                print("[WARN] Save queue still full", flush=True)
            worker.join(timeout=10)
        print("Stopped.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"[ERROR] {type(e).__name__}: {e}")
        raise