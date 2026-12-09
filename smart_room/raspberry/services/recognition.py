"""Camera -> YuNet/D3 -> HTTPS face recognition with opt-in diagnostics.

Identity data remains in RAM only for the pending entry session. Never
publish an occupancy entry until ESP32 confirms the infrared passage.
"""
import logging
import threading
import time
import uuid

from vision.camera import Camera
from vision.pipeline import VisionPipeline
from vision.preview import draw_debug

LOG = logging.getLogger(__name__)


class RecognitionService:
    def __init__(self, settings, uploader, uart, mqtt=None, preview=None, occupancy=None):
        self.settings = settings
        self.uploader = uploader
        self.uart = uart
        self.mqtt = mqtt
        self.occupancy = occupancy
        self.trigger_event = threading.Event()
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._run, name="camera-recognition", daemon=True)
        self.last_granted = 0.0
        self.last_denied = 0.0
        self.valid_faces = 0
        self.preview = preview
        self.last_status = "Camera initializing"
        self.last_debug = None
        self.upload_active = threading.Event()
        self.last_preview_detection = 0.0
        self.live_bbox = None
        self.live_score = None

    def start(self):
        self.thread.start()

    def request_scan(self):
        self.trigger_event.set()

    def _recognize_async(self, face):
        """HTTPS in a daemon worker to keep the live camera responsive."""
        try:
            response = self.uploader.recognize(face, purpose="entry")
            access = response["access"]
            LOG.info("Recognition received: recognized=%s, access=%s, id=%s",
                     response.get("recognized"), access["granted"], response["request_id"])
            self.last_status = "AUTHORIZED" if access["granted"] else "DENIED"
            if not access["granted"]:
                self.last_denied = time.monotonic()
            if access["granted"] and self.settings.open_door_on_grant and not self.stop_event.is_set():
                session_id = "door_" + uuid.uuid4().hex[:12]
                if self.occupancy is None or self.occupancy.authorize_entry(
                        session_id=session_id, person_id=str(response["person"]["id"]),
                        recognition_request_id=response["request_id"]):
                    try:
                        self.uart.send("open_door", source="recognition",
                                       command_id=session_id,
                                       recognition_request_id=response["request_id"])
                        LOG.info("[SERVO TX] open_door sent: %s", session_id)
                        self.last_granted = time.monotonic()
                    except Exception:
                        if self.occupancy is not None:
                            self.occupancy.cancel_entry(session_id)
                        raise
                else:
                    self.last_status = "Door busy: pending entry"
        except Exception:
            self.last_status = "Recognition/upload ERROR (see logs)"
            LOG.exception("Vision/upload/authorization step failed; door remains closed")
        finally:
            self.upload_active.clear()

    def _run(self):
        try:
            pipeline = VisionPipeline(
                self.settings.yunet_path, self.settings.d3_path,
                self.settings.yunet_score, self.settings.min_face_width,
                self.settings.min_laplacian_var,
                self.settings.max_abs_yaw, self.settings.max_abs_pitch, self.settings.min_face_ratio)
            camera = Camera(self.settings.camera_source, self.settings.camera_width,
                            self.settings.camera_height, self.settings.camera_fps,
                            self.settings.camera_backend)
        except Exception:
            LOG.exception("Unable to initialize camera / vision models")
            return
        LOG.info("Camera pipeline ready; scan_mode=%s", self.settings.scan_mode)
        last_scan = 0.0
        try:
            while not self.stop_event.is_set():
                frame = camera.read()
                if frame is None:
                    self.stop_event.wait(0.2)
                    continue
                now = time.monotonic()
                manual = self.trigger_event.is_set()
                periodic = self.settings.scan_mode == "periodic" and now-last_scan >= self.settings.scan_period
                should_scan = (manual or periodic) and not self.upload_active.is_set() and \
                              now-self.last_granted >= self.settings.recognition_cooldown and \
                              now-self.last_denied >= 3.0 and \
                              not (self.occupancy and self.occupancy.pending_entry)
                if should_scan:
                    self.trigger_event.clear()
                    last_scan = now
                    try:
                        face, debug = pipeline.process_with_diagnostics(frame)
                        self.last_debug = debug
                        self.valid_faces = self.valid_faces + 1 if face is not None else 0
                        if face is not None and self.valid_faces >= 2:
                            self.valid_faces = 0
                            self.last_status = "Uploading face to server..."
                            self.upload_active.set()
                            threading.Thread(target=self._recognize_async, args=(face,),
                                             name="recognition-upload", daemon=True).start()
                        else:
                            self.last_status = "REJECTED: " + debug.get("status", "unknown")
                    except Exception:
                        self.last_status = "Vision ERROR (see logs)"
                        LOG.exception("Face inference error")
                if self.preview is not None:
                    # Fast live YuNet bbox at <=4 Hz while D3/HTTPS stays periodic.
                    if now-self.last_preview_detection >= 0.25:
                        try:
                            detected = pipeline.yunet.detect(frame)
                            self.live_bbox = tuple(float(x) for x in detected[0][:4]) if detected else None
                            self.live_score = float(detected[0][-1]) if detected else None
                        except Exception:
                            LOG.exception("Preview YuNet detection error")
                        self.last_preview_detection = now
                    view_debug = dict(self.last_debug) if self.last_debug else {}
                    view_debug.update(bbox=self.live_bbox, score=self.live_score, landmarks=None)
                    self.preview.update(draw_debug(frame, view_debug, self.last_status))
        finally:
            camera.close()

    def stop(self):
        self.stop_event.set()
        self.trigger_event.set()
        if self.thread.is_alive():
            self.thread.join(timeout=3)
