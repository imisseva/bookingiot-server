"""Typed environment configuration for Raspberry Pi gateway."""
from dataclasses import dataclass
from pathlib import Path
import os
from urllib.parse import urlsplit

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env", override=False)


def _bool(name: str, default: bool = False) -> bool:
    val = os.getenv(name, str(default)).strip().lower()
    if val not in ("1", "0", "true", "false", "yes", "no", "on", "off"):
        raise ValueError(f"Invalid boolean {name}={val}")
    return val in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    room_id: str = os.getenv("ROOM_ID", "room-01")
    device_id: str = os.getenv("DEVICE_ID", "pi-room-01")
    mqtt_host: str = os.getenv("MQTT_HOST", "broker.mqttfy.com")
    mqtt_port: int = int(os.getenv("MQTT_PORT", "8883"))
    mqtt_username: str = os.getenv("MQTT_USERNAME", "")
    mqtt_password: str = os.getenv("MQTT_PASSWORD", "")
    mqtt_base: str = os.getenv("MQTT_TOPIC_BASE", "room/01").rstrip("/")
    mqtt_sensor_interval: float = float(os.getenv("MQTT_SENSOR_INTERVAL_SEC", "10"))
    esp_port: str = "auto"  # USB discovery, no manual port configuration
    esp_baud: int = int(os.getenv("ESP_UART_BAUD", "115200"))
    web_recognition_url: str = os.getenv("WEB_RECOGNITION_URL", "")
    web_device_token: str = os.getenv("WEB_DEVICE_TOKEN", "")
    spacebook_api_url: str = os.getenv("SPACEBOOK_API_URL", "").rstrip("/")
    upload_timeout: float = float(os.getenv("UPLOAD_TIMEOUT_SEC", "15"))
    voice_enabled: bool = _bool("VOICE_ENABLED", True)
    voice_timeout: float = float(os.getenv("VOICE_TIMEOUT_SEC", "120"))
    voice_wake_threshold: float = float(os.getenv("VOICE_WAKE_THRESHOLD", "0.20"))
    voice_audio_sink: str | None = os.getenv("VOICE_AUDIO_SINK") or None
    voice_save_recordings: bool = _bool("VOICE_SAVE_RECORDINGS", True)
    voice_follow_up_timeout: float = float(os.getenv("VOICE_FOLLOW_UP_TIMEOUT_SEC", "4.0"))
    voice_follow_up_prompt: bool = _bool("VOICE_FOLLOW_UP_PROMPT", False)
    voice_max_turns: int = int(os.getenv("VOICE_MAX_TURNS", "10"))
    voice_rms_min: float = float(os.getenv("VOICE_RMS_MIN", "0.0060"))
    voice_noise_factor: float = float(os.getenv("VOICE_NOISE_FACTOR", "2.4"))
    bluetooth_speaker_mac: str = os.getenv("BLUETOOTH_SPEAKER_MAC", "").strip()
    bluetooth_connect_timeout: float = float(os.getenv("BLUETOOTH_CONNECT_TIMEOUT_SEC", "10"))
    fire_alarm_enabled: bool = _bool("FIRE_ALARM_ENABLED", True)
    camera_source: str = os.getenv("CAMERA_SOURCE", "0")
    camera_backend: str = os.getenv("CAMERA_BACKEND", "auto")
    camera_width: int = int(os.getenv("CAMERA_WIDTH", "640"))
    camera_height: int = int(os.getenv("CAMERA_HEIGHT", "480"))
    camera_fps: int = int(os.getenv("CAMERA_FPS", "15"))
    min_face_ratio: float = float(os.getenv("MIN_FACE_WIDTH_RATIO", "0.24"))
    scan_mode: str = os.getenv("SCAN_MODE", "periodic")  # periodic | manual
    scan_period: float = float(os.getenv("SCAN_PERIOD_SEC", "3"))
    recognition_cooldown: float = float(os.getenv("RECOGNITION_COOLDOWN_SEC", "12"))
    open_door_on_grant: bool = _bool("OPEN_DOOR_ON_GRANT", True)
    yunet_score: float = float(os.getenv("YUNET_SCORE_THRESHOLD", "0.85"))
    min_face_width: int = int(os.getenv("MIN_FACE_WIDTH", "65"))
    min_laplacian_var: float = float(os.getenv("MIN_BLUR_VARIANCE", "35"))
    max_abs_yaw: float = float(os.getenv("MAX_ABS_YAW_DEG", "45"))
    max_abs_pitch: float = float(os.getenv("MAX_ABS_PITCH_DEG", "40"))
    jpeg_quality: int = int(os.getenv("JPEG_QUALITY", "92"))
    log_level: str = os.getenv("LOG_LEVEL", "INFO")
    occupancy_outbox_path: Path = Path(os.getenv("OCCUPANCY_OUTBOX_PATH", str(ROOT / "data" / "occupancy_outbox.sqlite3")))
    camera_window_enabled: bool = _bool("CAMERA_WINDOW_ENABLED", False)
    yunet_path: Path = ROOT / "models" / "yunet.onnx"
    d3_path: Path = ROOT / "models" / "d3.onnx"

    def resolved_base_url(self) -> str:
        """Return SpaceBook API base URL, falling back to WEB_RECOGNITION_URL origin."""
        if self.spacebook_api_url:
            return self.spacebook_api_url
        if self.web_recognition_url:
            parts = urlsplit(self.web_recognition_url)
            if parts.scheme and parts.netloc:
                return f"{parts.scheme}://{parts.netloc}"
        return ""

    def validate(self, require_endpoints: bool = True):
        if self.mqtt_sensor_interval <= 0:
            raise ValueError("MQTT_SENSOR_INTERVAL_SEC must be > 0")
        if self.scan_mode not in ("periodic", "manual"):
            raise ValueError("SCAN_MODE must be periodic or manual")
        if not 10 <= self.jpeg_quality <= 100:
            raise ValueError("JPEG_QUALITY must be 10..100")
        if not self.yunet_path.is_file() or not self.d3_path.is_file():
            raise FileNotFoundError("Missing raspberry/models/yunet.onnx or d3.onnx")
        if require_endpoints:
            if not self.web_recognition_url.startswith(("http://", "https://")):
                raise ValueError("WEB_RECOGNITION_URL must be an HTTP/HTTPS endpoint")
            if "YOUR-WEB-SERVER" in self.web_recognition_url or "YOUR-" in self.web_recognition_url:
                raise ValueError("Set a real WEB_RECOGNITION_URL in .env")
            if not self.web_device_token or self.web_device_token.startswith("REPLACE_"):
                raise ValueError("Set a real WEB_DEVICE_TOKEN in .env")


settings = Settings()
