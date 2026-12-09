"""Camera abstraction supporting USB/UVC (OpenCV) and CSI (Picamera2).

All frames returned in OpenCV BGR byte order. Only one owner thread reads.
Picamera2's format="RGB888" actually produces BGR-order arrays on Pi OS.
"""
import logging
import cv2

LOG = logging.getLogger(__name__)


class Camera:
    def __init__(self, source="0", width=640, height=480, fps=15, backend="auto"):
        if backend not in ("auto", "opencv", "picamera2"):
            raise ValueError("CAMERA_BACKEND must be auto, opencv, or picamera2")
        source = int(source) if str(source).isdigit() else str(source)
        self.cap = None
        self.picam = None
        self.backend = None
        if backend in ("auto", "opencv"):
            cap = cv2.VideoCapture(source)
            if cap.isOpened():
                if isinstance(source, int):
                    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
                    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
                    cap.set(cv2.CAP_PROP_FPS, fps)
                    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                self.cap = cap
                self.backend = "opencv"
                LOG.info("Camera initialized with OpenCV: %s", source)
                return
            cap.release()
            if backend == "opencv":
                raise RuntimeError(f"Cannot open OpenCV camera source {source}")
        if backend in ("auto", "picamera2"):
            try:
                from picamera2 import Picamera2
                self.picam = Picamera2()
                cfg = self.picam.create_video_configuration(
                    main={"size": (width, height), "format": "RGB888"},
                    controls={"FrameRate": float(fps)}, buffer_count=3)
                self.picam.configure(cfg)
                self.picam.start()
                self.backend = "picamera2"
                LOG.info("Camera initialized with Picamera2 CSI")
                return
            except Exception as exc:
                if self.picam is not None:
                    try:
                        self.picam.close()
                    except Exception:
                        pass
                self.picam = None
                raise RuntimeError("Cannot open CSI camera using Picamera2; install python3-picamera2") from exc
        raise RuntimeError("No available camera backend")

    def read(self):
        if self.backend == "picamera2":
            return self.picam.capture_array()  # already BGR for RGB888
        success, frame = self.cap.read()
        return frame if success else None

    def close(self):
        if self.cap is not None:
            self.cap.release()
        if self.picam is not None:
            self.picam.stop()
            self.picam.close()
