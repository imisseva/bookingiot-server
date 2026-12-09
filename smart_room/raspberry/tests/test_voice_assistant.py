"""Unit tests for SpaceBook AgentClient and multi-turn VoiceAssistantService."""
import base64
from dataclasses import replace
import threading
import unittest

import numpy as np

from audio.bluetooth import ensure_bluetooth_speaker_connected
from audio.fire_alarm import FireAlarmService
from audio.voice_assistant import CHUNK, SR, VoiceAssistantService, VoiceState
from communication.agent_client import AgentClient, AgentReply
from config import Settings


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs))
        return FakeResponse(self.payload)

    def get(self, url, **kwargs):
        self.calls.append(("GET", url, kwargs))
        return FakeResponse(self.payload)

    def close(self):
        pass


class FakeMic:
    def __init__(self):
        self.started = True
        self.stop_calls = 0
        self.start_calls = 0

    def stop(self):
        self.started = False
        self.stop_calls += 1

    def start(self):
        self.started = True
        self.start_calls += 1


class FakeDetector:
    def __init__(self, scores):
        self.scores = list(scores)
        self.resets = 0

    def predict(self, _pcm):
        val = self.scores.pop(0) if self.scores else 0.0
        return {"alexa": val}

    def reset(self):
        self.resets += 1


class FakeVoiceGate:
    def __init__(self, levels):
        self.levels = list(levels)
        self.resets = 0

    def measure(self, _pcm):
        return self.levels.pop(0) if self.levels else 0.0

    def reset(self):
        self.resets += 1


class FakeCleaner:
    def process(self, pcm16):
        return np.zeros(len(pcm16), dtype=np.float32), 0.0, 1.0


class FakeAgentClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def send_voice(self, wav_bytes, filename="command.wav"):
        self.calls.append((wav_bytes, filename))
        return self.replies.pop(0)


class AgentClientTests(unittest.TestCase):
    def test_send_voice_decodes_mp3_and_omits_room_fields(self):
        mp3_raw = b"ID3-fake-mp3"
        payload = {
            "success": True,
            "request_id": "agent_123",
            "room_id": "room-01",
            "transcript": "Tắt đèn",
            "action": "light_control",
            "reply_text": "Đã tắt đèn.",
            "data": {"ok": True},
            "audio_base64": base64.b64encode(mp3_raw).decode("ascii"),
            "audio_mime_type": "audio/mpeg",
        }
        session = FakeSession(payload)
        s = replace(
            Settings(),
            web_recognition_url="https://api.example.com/api/v1/recognitions",
            web_device_token="tok_secret",
            spacebook_api_url="",
        )
        client = AgentClient(s, session=session)
        reply = client.send_voice(b"RIFF....", filename="q.wav")

        self.assertEqual(reply.request_id, "agent_123")
        self.assertEqual(reply.audio_bytes, mp3_raw)
        self.assertEqual(reply.reply_text, "Đã tắt đèn.")
        method, url, kwargs = session.calls[0]
        self.assertEqual(method, "POST")
        self.assertEqual(url, "https://api.example.com/api/agent/device/voice/")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer tok_secret")
        self.assertNotIn("data", kwargs)
        self.assertNotIn("json", kwargs)

    def test_send_voice_handles_null_audio_with_tts_error(self):
        payload = {
            "success": True,
            "request_id": "agent_456",
            "room_id": "room-01",
            "transcript": "Xin chào",
            "action": "chat",
            "reply_text": "Chào bạn.",
            "audio_base64": None,
            "tts_error": "tts_unavailable",
        }
        session = FakeSession(payload)
        s = replace(
            Settings(),
            spacebook_api_url="http://192.168.1.10:8001",
            web_device_token="tok_secret",
        )
        client = AgentClient(s, session=session)
        reply = client.send_voice(b"RIFF....")
        self.assertIsNone(reply.audio_bytes)
        self.assertEqual(reply.tts_error, "tts_unavailable")
        self.assertEqual(reply.reply_text, "Chào bạn.")

    def test_settings_resolved_base_url_and_https_validation(self):
        s = replace(
            Settings(),
            web_recognition_url="https://spacebook.example/api/v1/recognitions",
            web_device_token="tok_real",
            spacebook_api_url="",
        )
        self.assertEqual(s.resolved_base_url(), "https://spacebook.example")
        s.validate(require_endpoints=True)


class MultiTurnStateMachineTests(unittest.TestCase):
    def test_multi_turn_follow_up_without_wake_word_then_rests_on_silence(self):
        # Turn 1: 1 chunk to trigger wake word (score 0.8)
        # Capture 1: 13 chunks (~1.04s) speech (0.05) + 15 chunks (1.2s) silence (0.001) -> finishes
        # Follow-up Capture 2 (NO wake word): 13 chunks speech + 15 chunks silence -> finishes
        # Follow-up Capture 3 (NO wake word): 50 chunks silence (>= 4.0s timeout) -> COOLDOWN -> WAIT_WAKE
        silence_for_timeout = int(round(4.0 * SR / CHUNK)) + 1
        levels = (
            [0.001]  # WAIT_WAKE chunk
            + [0.05] * 13 + [0.001] * 15  # Turn 1 capture
            + [0.05] * 13 + [0.001] * 15  # Turn 2 follow-up capture
            + [0.001] * silence_for_timeout  # Turn 3 silence -> timeout -> COOLDOWN
        )

        replies = [
            AgentReply(True, "r1", "room-01", "Bật đèn", "light_control", "Đã bật đèn.", {}, b"mp3-1", "audio/mpeg"),
            AgentReply(True, "r2", "room-01", "Bật quạt", "fan_control", "Đã bật quạt.", {}, b"mp3-2", "audio/mpeg"),
        ]
        agent = FakeAgentClient(replies)
        s = replace(
            Settings(),
            voice_save_recordings=False,
            voice_follow_up_timeout=4.0,
            voice_follow_up_prompt=True,
            voice_max_turns=5,
        )
        stop_event = threading.Event()
        svc = VoiceAssistantService(s, agent, stop_event=stop_event)

        spoken = []
        played = []
        beeps = []
        now_t = [0.0]

        def fake_monotonic():
            return now_t[0]

        def fake_read(_mic, _nc, _nr):
            now_t[0] += CHUNK / SR
            return np.zeros(CHUNK, dtype=np.int16), False

        def fake_speak(text, _sink=None):
            spoken.append(text)

        def fake_play(reply):
            played.append(reply.request_id)
            if len(played) == 2:
                # After 2nd reply, let Turn 3 run until COOLDOWN -> WAIT_WAKE, then stop on next read
                pass

        detector = FakeDetector([0.8])
        gate = FakeVoiceGate(levels)
        mic = FakeMic()

        # Stop when we return to WAIT_WAKE after COOLDOWN (when levels are exhausted)
        orig_read = fake_read

        def read_and_stop_after_cooldown(m, nc, nr):
            if not gate.levels and svc.state == VoiceState.WAIT_WAKE:
                stop_event.set()
            return orig_read(m, nc, nr)

        svc._run_loop(
            mic=mic,
            native_chunk=CHUNK,
            mic_rate=SR,
            detector=detector,
            wake_keys=["alexa"],
            voice_gate=gate,
            speech_gate=0.01,
            cleaner=FakeCleaner(),
            read_fn=read_and_stop_after_cooldown,
            flush_fn=lambda _m, _nc: None,
            speak_fn=fake_speak,
            play_reply_fn=fake_play,
            play_beep_fn=lambda wav, _sink=None: beeps.append(wav),
            sleep_fn=lambda _sec: None,
            monotonic_fn=fake_monotonic,
        )

        # Only 1 wake greeting, 2 server voice calls, 2 played replies, 2 follow-up prompts
        self.assertEqual(len(agent.calls), 2)
        self.assertEqual(played, ["r1", "r2"])
        self.assertEqual(len(spoken), 3)  # 1 greeting + 2 follow-up cushion prompts
        # 1 initial wait-ready beep + 2 capture-done beeps + 1 session-end beep
        self.assertEqual(len(beeps), 4)
        self.assertEqual(beeps[0], svc._wait_ready_beep)
        self.assertEqual(beeps[1], svc._capture_done_beep)
        self.assertEqual(beeps[2], svc._capture_done_beep)
        self.assertEqual(beeps[3], svc._session_end_beep)
        self.assertEqual(svc.state, VoiceState.WAIT_WAKE)


class BluetoothAndFireAlarmTests(unittest.TestCase):
    def test_bluetooth_auto_connect_and_sets_default_sink(self):
        calls = []

        class Proc:
            def __init__(self, rc=0, stdout="", stderr=""):
                self.returncode = rc
                self.stdout = stdout
                self.stderr = stderr

        def fake_run(cmd, **_kwargs):
            calls.append(cmd)
            if cmd[:2] == ["bluetoothctl", "info"]:
                return Proc(0, "Device AA:BB:CC:DD:EE:FF\n\tConnected: no\n")
            if cmd[:2] == ["bluetoothctl", "connect"]:
                return Proc(0, "Connection successful\n")
            if cmd[:3] == ["pactl", "list", "short"]:
                return Proc(0, "1\tbluez_output.aa_bb_cc_dd_ee_ff.1\tPipeWire\ts16le\n")
            return Proc(0, "")

        ok = ensure_bluetooth_speaker_connected(
            "AA:BB:CC:DD:EE:FF",
            runner=fake_run,
            which=lambda name: f"/usr/bin/{name}",
        )
        self.assertTrue(ok)
        self.assertIn(["bluetoothctl", "connect", "AA:BB:CC:DD:EE:FF"], calls)
        self.assertIn(["pactl", "set-default-sink", "bluez_output.aa_bb_cc_dd_ee_ff.1"], calls)

    def test_fire_alarm_loops_until_cleared(self):
        sirens = []
        warnings = []
        stop = threading.Event()
        alarm_done = threading.Event()

        def fake_siren(_wav, _sink=None):
            sirens.append(1)
            if len(sirens) >= 3:
                alarm.set_fire_detected(False)
                alarm_done.set()

        def fake_speak(text, _sink=None):
            warnings.append(text)

        alarm = FireAlarmService(
            Settings(),
            stop_event=stop,
            speak_fn=fake_speak,
            play_siren_fn=fake_siren,
        )
        alarm.start()
        alarm.set_fire_detected(True)
        self.assertTrue(alarm_done.wait(timeout=2.0))
        alarm.stop()

        self.assertGreaterEqual(len(sirens), 3)
        self.assertGreaterEqual(len(warnings), 1)
        self.assertFalse(alarm.fire_active.is_set())


if __name__ == "__main__":
    unittest.main()
