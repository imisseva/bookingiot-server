"""HTTP client for SpaceBook Agent Voice/Chat API and node config."""
import base64
from dataclasses import dataclass
import logging
from typing import Any

import requests

LOG = logging.getLogger(__name__)

MAX_VOICE_BYTES = 10 * 1024 * 1024  # 10 MiB server limit


@dataclass(frozen=True)
class AgentReply:
    success: bool
    request_id: str
    room_id: str
    transcript: str
    action: str
    reply_text: str
    data: dict[str, Any]
    audio_bytes: bytes | None
    audio_mime_type: str | None
    tts_error: str | None = None


class AgentClient:
    """Talks to SpaceBook /api/agent/device/voice/ and /api/agent/device/chat/."""

    def __init__(self, settings, session: requests.Session | None = None):
        self.settings = settings
        self.session = session or requests.Session()
        self.base_url = settings.resolved_base_url().rstrip("/")
        self.timeout = float(getattr(settings, "voice_timeout", 120.0))

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.settings.web_device_token}",
            "Accept": "application/json",
        }

    def _ensure_base_url(self) -> str:
        if not self.base_url:
            raise ValueError(
                "SpaceBook API base URL is not configured "
                "(set SPACEBOOK_API_URL or WEB_RECOGNITION_URL)"
            )
        return self.base_url

    @staticmethod
    def _parse_reply(payload: dict[str, Any]) -> AgentReply:
        audio_b64 = payload.get("audio_base64")
        audio_bytes: bytes | None = None
        if isinstance(audio_b64, str) and audio_b64:
            try:
                audio_bytes = base64.b64decode(audio_b64)
            except Exception as exc:
                LOG.warning("Failed to decode audio_base64: %s", exc)

        return AgentReply(
            success=bool(payload.get("success", True)),
            request_id=str(payload.get("request_id") or ""),
            room_id=str(payload.get("room_id") or ""),
            transcript=str(payload.get("transcript") or ""),
            action=str(payload.get("action") or ""),
            reply_text=str(payload.get("reply_text") or ""),
            data=payload.get("data") if isinstance(payload.get("data"), dict) else {},
            audio_bytes=audio_bytes,
            audio_mime_type=payload.get("audio_mime_type"),
            tts_error=payload.get("tts_error"),
        )

    def send_voice(self, wav_bytes: bytes, filename: str = "command.wav") -> AgentReply:
        """Upload captured WAV audio to POST /api/agent/device/voice/."""
        if not wav_bytes:
            raise ValueError("Voice audio payload is empty")
        if len(wav_bytes) > MAX_VOICE_BYTES:
            raise ValueError(f"Voice audio exceeds 10 MiB limit ({len(wav_bytes)} bytes)")

        base = self._ensure_base_url()
        url = f"{base}/api/agent/device/voice/"
        response = self.session.post(
            url,
            headers=self._headers(),
            files={"file": (filename, wav_bytes, "audio/wav")},
            timeout=(10, self.timeout),
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError("Agent voice endpoint returned non-object JSON")
        return self._parse_reply(payload)

    def send_chat(self, text: str) -> AgentReply:
        """Send text prompt to POST /api/agent/device/chat/."""
        cleaned = (text or "").strip()
        if not 1 <= len(cleaned) <= 1500:
            raise ValueError("Chat text must be 1..1500 characters")

        base = self._ensure_base_url()
        url = f"{base}/api/agent/device/chat/"
        response = self.session.post(
            url,
            headers=self._headers(),
            json={"text": cleaned},
            timeout=(10, self.timeout),
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError("Agent chat endpoint returned non-object JSON")
        return self._parse_reply(payload)

    def fetch_node_config(self) -> dict[str, Any]:
        """Fetch GET /api/iot/node/config/ to verify room_id and topic prefix."""
        base = self._ensure_base_url()
        url = f"{base}/api/iot/node/config/"
        response = self.session.get(url, headers=self._headers(), timeout=10)
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError("Node config endpoint returned non-object JSON")
        return payload

    def close(self):
        self.session.close()
