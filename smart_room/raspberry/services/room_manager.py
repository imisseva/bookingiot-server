"""Local read-only room snapshot (server remains DB system of record).

ESP32 is the safety controller. This cache is informational and should never
be used as a certified fire alarm or as proof that a motor physically moved.
"""
from dataclasses import dataclass
from threading import Lock
from datetime import datetime, timezone


@dataclass(frozen=True)
class RoomSnapshot:
    temperature_c: float | None = None
    fire_detected: bool | None = None
    fan_level: int | None = None
    light_level: int | None = None
    updated_at: str | None = None


class RoomManager:
    def __init__(self):
        self.lock = Lock()
        self._snapshot = RoomSnapshot()

    def update(self, **values):
        with self.lock:
            current = dict(self._snapshot.__dict__)
            current.update(values)
            current['updated_at'] = datetime.now(timezone.utc).isoformat()
            self._snapshot = RoomSnapshot(**current)

    def snapshot(self):
        with self.lock:
            return self._snapshot
