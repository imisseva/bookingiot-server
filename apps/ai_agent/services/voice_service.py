"""Server-side proxy for the configured voice inference service."""
import os

import requests


class VoiceServiceError(Exception):
    pass


def _base_url():
    url = os.getenv('HF_VOICE_API_URL', '').strip().rstrip('/')
    if not url or not url.startswith(('https://', 'http://')):
        raise VoiceServiceError('voice_service_not_configured')
    return url


def transcribe_audio(upload):
    try:
        response = requests.post(
            f'{_base_url()}/stt',
            files={'file': (upload.name, upload, upload.content_type or 'application/octet-stream')},
            timeout=180,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get('text'), str):
            raise VoiceServiceError('invalid_stt_response')
        return payload['text'].strip()
    except (requests.RequestException, ValueError) as exc:
        raise VoiceServiceError('stt_unavailable') from exc


def synthesize_speech(text):
    try:
        response = requests.post(
            f'{_base_url()}/tts',
            json={'text': text, 'voice': 'female', 'rate': '+0%'},
            headers={'Accept': 'audio/mpeg, */*'},
            timeout=90,
        )
        response.raise_for_status()
        if not response.content or 'json' in response.headers.get('Content-Type', '').lower():
            raise VoiceServiceError('invalid_tts_response')
        return response.content
    except requests.RequestException as exc:
        raise VoiceServiceError('tts_unavailable') from exc
