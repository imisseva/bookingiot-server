"""Voice wake-word, audio cleanup, Bluetooth, fire alarm, and multi-turn assistant package."""
from audio.bluetooth import ensure_bluetooth_speaker_connected
from audio.fire_alarm import FireAlarmService
from audio.voice_assistant import VoiceAssistantService, VoiceState

__all__ = [
    "FireAlarmService",
    "VoiceAssistantService",
    "VoiceState",
    "ensure_bluetooth_speaker_connected",
]
