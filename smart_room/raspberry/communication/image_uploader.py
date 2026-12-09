"""HTTPS multipart face upload to Web backend (NOT Hugging Face).

The Web backend is solely responsible for calling HF /extract_single and
matching identity. A valid allow decision comes from Web authorization.
"""
from datetime import datetime, timezone
import logging
import uuid

import cv2
import requests

LOG = logging.getLogger(__name__)


class ImageUploader:
    def __init__(self, settings, session=None):
        self.settings = settings
        self.session = session or requests.Session()

    def recognize(self, aligned, purpose="entry"):
        if aligned.bgr112.shape != (112, 112, 3):
            raise ValueError("Only aligned 112x112 BGR face may be uploaded")
        ok, encoded = cv2.imencode(".jpg", aligned.bgr112,
                                   [cv2.IMWRITE_JPEG_QUALITY, self.settings.jpeg_quality])
        if not ok:
            raise ValueError("Unable to encode aligned JPEG")
        request_id = "rec_" + uuid.uuid4().hex
        yaw, pitch, roll = aligned.pose
        fields = {"request_id": request_id,
                  "room_id": self.settings.room_id,
                  "device_id": self.settings.device_id,
                  "purpose": purpose,
                  "captured_at": datetime.now(timezone.utc).isoformat(),
                  "yaw": str(yaw), "pitch": str(pitch), "roll": str(roll)}
        response = self.session.post(
            self.settings.web_recognition_url,
            data=fields,
            files={"image": ("aligned.jpg", encoded.tobytes(), "image/jpeg")},
            headers={"Authorization": "Bearer " + self.settings.web_device_token},
            timeout=(5, self.settings.upload_timeout))
        response.raise_for_status()
        reply = response.json()
        if not isinstance(reply, dict) or reply.get("request_id") != request_id:
            raise ValueError("Backend returned a mismatched/invalid request_id")
        access = reply.get("access")
        if not isinstance(access, dict) or type(access.get("granted")) is not bool:
            raise ValueError("Backend must return access.granted boolean")
        if type(reply.get("recognized")) is not bool:
            raise ValueError("Backend must return recognized boolean")
        person = reply.get("person")
        if access["granted"] is True:
            if reply["recognized"] is not True or not isinstance(person, dict) or not person.get("id"):
                raise ValueError("Backend granted access without recognized person id")
        return reply

    def close(self):
        self.session.close()
