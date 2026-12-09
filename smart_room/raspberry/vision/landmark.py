"""D3/V4.7 ONNX preprocessing exactly matches WFLW validation notebook.

INPUT: RGB 256x256, CHW float32, /255, NO ImageNet mean/std.
CROP: square centered on bbox, size=ceil(max(w,h)*1.25), zero padding.
OUTPUT: landmarks98 [1,98,2] normalized to crop; pose_deg [1,3] yaw/pitch/roll.
"""
from dataclasses import dataclass
import cv2
import numpy as np


@dataclass
class FaceGeometry:
    crop_rgb: np.ndarray
    left: int
    top: int
    side: int

    def to_original(self, normalized: np.ndarray) -> np.ndarray:
        out = np.asarray(normalized, dtype=np.float32).copy() * float(self.side)
        out[:, 0] += self.left
        out[:, 1] += self.top
        return out


def make_square_crop(image_bgr: np.ndarray, bbox_xywh, scale=1.25, size=256) -> FaceGeometry:
    """Deterministic notebook validation crop; do not clamp the square to frame."""
    h, w = image_bgr.shape[:2]
    x, y, bw, bh = map(float, bbox_xywh[:4])
    if not np.isfinite([x, y, bw, bh]).all() or min(bw, bh) <= 0:
        raise ValueError("Invalid face bounding box")
    cx = x + bw / 2.0
    cy = y + bh / 2.0
    side_float = max(bw, bh) * scale
    side = int(np.ceil(side_float))
    left = int(np.floor(cx - side_float / 2.0))
    top = int(np.floor(cy - side_float / 2.0))
    right = left + side
    bottom = top + side
    pad_l, pad_t = max(0, -left), max(0, -top)
    pad_r, pad_b = max(0, right - w), max(0, bottom - h)
    padded = cv2.copyMakeBorder(image_bgr, pad_t, pad_b, pad_l, pad_r,
                                cv2.BORDER_CONSTANT, value=(0, 0, 0))
    crop = padded[top + pad_t:top + pad_t + side,
                  left + pad_l:left + pad_l + side]
    if crop.shape != (side, side, 3):
        raise RuntimeError(f"Unexpected crop: {crop.shape}")
    crop_rgb = cv2.cvtColor(cv2.resize(crop, (size, size), interpolation=cv2.INTER_LINEAR),
                            cv2.COLOR_BGR2RGB)
    return FaceGeometry(crop_rgb, left, top, side)


class D3Landmark:
    """Use OpenCV DNN to avoid requiring a heavy PyTorch runtime on Pi."""
    def __init__(self, model_path):
        self.net = cv2.dnn.readNetFromONNX(str(model_path))
        self.output_names = self.net.getUnconnectedOutLayersNames()
        if len(self.output_names) != 2:
            raise RuntimeError(f"Expected two ONNX outputs, got {self.output_names}")

    def predict(self, image_bgr: np.ndarray, bbox_xywh):
        geom = make_square_crop(image_bgr, bbox_xywh)
        chw = np.ascontiguousarray(geom.crop_rgb.transpose(2, 0, 1)[None].astype(np.float32) / 255.0)
        self.net.setInput(chw)
        result = self.net.forward(list(self.output_names))
        outputs = {name: result[i] for i, name in enumerate(self.output_names)}
        # Validate named ONNX outputs and shapes; never guess order silently.
        pts = outputs.get("landmarks98")
        pose = outputs.get("pose_deg")
        if pts is None or pose is None:
            raise RuntimeError(f"Missing named ONNX outputs: {list(outputs)}")
        if pts.shape != (1, 98, 2) or pose.shape != (1, 3):
            raise RuntimeError(f"Unexpected D3 shapes: {pts.shape}, {pose.shape}")
        if not np.isfinite(pts).all() or not np.isfinite(pose).all():
            raise ValueError("D3 output is not finite")
        return geom.to_original(pts[0]), tuple(float(x) for x in pose[0]), geom
