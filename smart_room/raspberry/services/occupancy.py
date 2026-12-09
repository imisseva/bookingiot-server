"""Confirmed IR passages -> EXACT backend MQTT event/ACK JSON contract.

The Pi stores unacknowledged payloads in local SQLite (delivery queue only,
NOT the Web Server's occupancy database). Server ACK with status=recorded
is the only condition that deletes an event. Retries preserve event_id.
"""
import json
import logging
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

LOG = logging.getLogger(__name__)


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class OccupancyService:
    def __init__(self, settings, mqtt_client, db_path=None, retry_seconds=5.0):
        self.settings = settings
        self.mqtt = mqtt_client
        self.lock = threading.RLock()
        self.retry_seconds = retry_seconds
        path = Path(db_path or getattr(settings, "occupancy_outbox_path", Path(__file__).resolve().parents[1] / "data" / "occupancy_outbox.sqlite3"))
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS unacked (event_id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        self.db.commit()
        self.last_sent = {}
        self.pending_entry = None

    def authorize_entry(self, *, session_id, person_id, recognition_request_id):
        """Bind a single Pi->ESP open_door command to the recognized identity."""
        if not all(isinstance(x, str) and x for x in (session_id, person_id, recognition_request_id)):
            raise ValueError("Invalid authorization fields")
        with self.lock:
            if self.pending_entry and time.monotonic() < self.pending_entry["deadline"]:
                LOG.warning("Door already has pending recognized entry: refusing overlapping grant")
                return False
            self.pending_entry = {"session_id": session_id, "person_id": person_id,
                                  "recognition_request_id": recognition_request_id,
                                  "deadline": time.monotonic() + 30.0}
        return True

    def cancel_entry(self, session_id):
        with self.lock:
            if self.pending_entry and self.pending_entry["session_id"] == session_id:
                self.pending_entry = None

    def on_uart(self, obj):
        kind = obj.get("type")
        if kind == "command_result":
            if obj.get("device") == "door" and obj.get("ok") is False:
                self.cancel_entry(obj.get("id"))
            return
        if kind not in ("entry_confirmed", "exit_confirmed"):
            return
        if kind == "entry_confirmed":
            session_id = obj.get("session_id")
            with self.lock:
                session = self.pending_entry
                if (not session or session["session_id"] != session_id or
                        time.monotonic() > session["deadline"]):
                    LOG.warning("Ignored entry without matching live recognition session: %s", session_id)
                    return
                self.pending_entry = None
            event = self._make_event("person_entered", "in", 1,
                                     session["person_id"], session["recognition_request_id"])
        else:
            event = self._make_event("person_exited", "out", -1, None, None)
        self.enqueue_event(event)

    def _make_event(self, event_type, direction, delta, person_id, recognition_request_id):
        # Preserve all user-specified field names/types; no added server fields.
        return {"event_id": "occ_" + uuid.uuid4().hex,
                "room_id": self.settings.room_id,
                "type": event_type,
                "direction": direction,
                "delta": delta,
                "person_id": person_id,
                "recognition_request_id": recognition_request_id,
                "source": "infrared_sequence_confirmed",
                "occurred_at": utc_now()}

    def enqueue_event(self, event):
        with self.lock:
            self.db.execute("INSERT INTO unacked (event_id, payload) VALUES (?, ?)",
                            (event["event_id"], json.dumps(event, ensure_ascii=False, separators=(",", ":"))))
            self.db.commit()  # Persist BEFORE first publish to survive Pi restart.
        self.tick()

    def on_ack(self, obj):
        # Exactly the server contract: event_id, room_id, status, recorded_at.
        if (not isinstance(obj, dict) or obj.get("room_id") != self.settings.room_id
                or obj.get("status") != "recorded"
                or not isinstance(obj.get("event_id"), str)
                or not isinstance(obj.get("recorded_at"), str)):
            LOG.warning("Ignoring invalid/non-recorded occupancy ACK: %s", obj)
            return
        event_id = obj["event_id"]
        with self.lock:
            cursor = self.db.execute("DELETE FROM unacked WHERE event_id=?", (event_id,))
            self.db.commit()
            self.last_sent.pop(event_id, None)
        if cursor.rowcount:
            LOG.info("Occupancy event %s committed by server; removed from local retry queue", event_id)

    def tick(self):
        if not getattr(self.mqtt, "connected", True):
            return
        now = time.monotonic()
        with self.lock:
            if self.pending_entry and now >= self.pending_entry["deadline"]:
                self.pending_entry = None
            rows = self.db.execute("SELECT event_id,payload FROM unacked ORDER BY rowid").fetchall()
            for event_id, payload in rows:
                if now - self.last_sent.get(event_id, float("-inf")) < self.retry_seconds:
                    continue
                event = json.loads(payload)
                # This publish is QoS1, never retained. MQTT PUBACK != database ACK.
                self.mqtt.publish("occupancy/events", event, qos=1, retain=False)
                self.last_sent[event_id] = now

    def pending_count(self):
        with self.lock:
            return self.db.execute("SELECT count(*) FROM unacked").fetchone()[0]

    def close(self):
        with self.lock:
            self.db.close()
