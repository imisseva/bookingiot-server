"""ArcFace five-point alignment from WFLW 98 landmarks.

Coordinates follow the SAME target template and expand_ratio=1.2 as original
Hugging Face processing.py. 2D affine does not de-rotate yaw/pitch in 3D.
"""
import cv2
import numpy as np

ARCFACE_TEMPLATE = np.array([
    [38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366],
    [41.5493, 92.3655], [70.7299, 92.2041]
], dtype=np.float32)


def five_points_from_wflw98(points: np.ndarray, eye_method: str = "pupil") -> np.ndarray:
    pts = np.asarray(points, dtype=np.float32)
    if pts.shape != (98, 2):
        raise ValueError("Expected 98 WFLW landmarks")
    # WFLW standard: 96/97 pupils, 54 nose tip, 76/82 mouth corners.
    # Use eye contours as fallback when pupils are grossly out of the eye region.
    contours = np.array([pts[60:68].mean(axis=0), pts[68:76].mean(axis=0)], dtype=np.float32)
    pupils = np.array([pts[96], pts[97]], dtype=np.float32)
    if eye_method == "pupil":
        eye_span = float(np.linalg.norm(contours[1] - contours[0]))
        displacement = np.linalg.norm(pupils - contours, axis=1)
        eyes = pupils if eye_span > 1 and np.all(displacement < eye_span * 0.3) else contours
    elif eye_method == "contour":
        eyes = contours
    else:
        raise ValueError("eye_method must be pupil or contour")
    eyes = eyes[np.argsort(eyes[:, 0])]
    mouth = np.array([pts[76], pts[82]], dtype=np.float32)
    mouth = mouth[np.argsort(mouth[:, 0])]
    return np.vstack([eyes, pts[54], mouth]).astype(np.float32)


def align_arcface_112(image_bgr: np.ndarray, landmarks98: np.ndarray,
                      expand_ratio: float = 1.2) -> np.ndarray:
    source = five_points_from_wflw98(landmarks98)
    if not np.isfinite(source).all() or np.linalg.norm(source[1] - source[0]) < 5:
        raise ValueError("Invalid five-point face landmarks")
    center = np.array([56.0, 56.0], dtype=np.float32)
    target = ((ARCFACE_TEMPLATE - center) / expand_ratio + center).astype(np.float32)
    matrix, _ = cv2.estimateAffinePartial2D(source, target, method=cv2.LMEDS)
    if matrix is None or not np.isfinite(matrix).all():
        raise ValueError("Face alignment failed")
    return cv2.warpAffine(image_bgr, matrix, (112, 112),
                          flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                          borderValue=(0, 0, 0))
