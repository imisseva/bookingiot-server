"""Complete YuNet -> D3 -> ArcFace align inference pipeline."""
from dataclasses import dataclass
import cv2
import numpy as np

from vision.yunet import YuNet
from vision.landmark import D3Landmark
from vision.alignment import align_arcface_112


@dataclass
class AlignedFace:
    bgr112: np.ndarray
    pose: tuple[float, float, float]
    landmarks98: np.ndarray
    bbox_xywh: tuple[float, float, float, float]
    detection_score: float
    blur_score: float


class VisionPipeline:
    def __init__(self, yunet_path, d3_path, score_threshold=0.85, min_face_width=65,
                 min_blur_variance=35, max_yaw=45, max_pitch=40, min_face_ratio=0.24):
        self.yunet = YuNet(yunet_path, score_threshold)
        self.d3 = D3Landmark(d3_path)
        self.min_face_width = min_face_width
        self.min_face_ratio = min_face_ratio
        self.min_blur_variance = min_blur_variance
        self.max_yaw = max_yaw
        self.max_pitch = max_pitch

    def process(self, frame_bgr):
        face, _ = self.process_with_diagnostics(frame_bgr)
        return face

    def process_with_diagnostics(self, frame_bgr):
        """Same recognition decisions, plus metadata for the opt-in debug camera."""
        debug = {"status": "no_face", "bbox": None, "landmarks": None,
                 "blur": None, "pose": None, "score": None}
        faces = self.yunet.detect(frame_bgr)
        if not faces:
            return None, debug
        f = faces[0]
        x, y, bw, bh = [float(v) for v in f[:4]]
        debug.update(bbox=(x, y, bw, bh), score=float(f[-1]))
        if bw < max(self.min_face_width, frame_bgr.shape[1] * self.min_face_ratio) or bh < self.min_face_width:
            debug["status"] = "face_too_small"
            return None, debug
        h, w = frame_bgr.shape[:2]
        a, b = max(0, int(x)), max(0, int(y))
        c, d = min(w, int(x+bw)), min(h, int(y+bh))
        if c <= a or d <= b:
            debug["status"] = "face_outside_frame"
            return None, debug
        grey = cv2.cvtColor(frame_bgr[b:d, a:c], cv2.COLOR_BGR2GRAY)
        blur = float(cv2.Laplacian(grey, cv2.CV_64F).var())
        debug["blur"] = blur
        if blur < self.min_blur_variance:
            debug["status"] = "blur_too_high"
            return None, debug
        pts, pose, _ = self.d3.predict(frame_bgr, (x, y, bw, bh))
        debug.update(pose=pose, landmarks=pts)
        if abs(pose[0]) > self.max_yaw or abs(pose[1]) > self.max_pitch:
            debug["status"] = "pose_rejected"
            return None, debug
        aligned = align_arcface_112(frame_bgr, pts)
        debug["status"] = "accepted_for_upload"
        return AlignedFace(aligned, pose, pts, (x, y, bw, bh), float(f[-1]), blur), debug
