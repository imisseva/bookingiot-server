"""Safe interface for FUTURE local speech/LLM; no model included yet.

LLM must never send raw UART frames or unvalidated arbitrary GPIO commands.
"""
class RoomTools:
    def __init__(self, device_manager, room_manager):
        self.devices = device_manager
        self.room = room_manager

    def set_fan(self, percent: int):
        return self._set_level("fan", percent)

    def set_light(self, percent: int):
        return self._set_level("light", percent)

    def _set_level(self, device: str, percent: int):
        if type(percent) is not int or not 0 <= percent <= 100:
            raise ValueError("Percent must be an integer between 0 and 100")
        return {"command_id": self.devices.set_local(device, percent, source="llm"),
                "status": "pending"}

    def get_room_status(self):
        return self.room.snapshot().__dict__
