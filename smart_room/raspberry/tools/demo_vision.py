"""Offline still-image D3 pipeline test, does NOT contact Web/HF or control door.

Run: python tools/demo_vision.py /path/to/face.jpg [output.jpg]
"""
import sys
from pathlib import Path
import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import settings
from vision.pipeline import VisionPipeline


def main():
    if len(sys.argv) < 2:
        raise SystemExit('Usage: python tools/demo_vision.py INPUT_IMAGE [OUTPUT_IMAGE]')
    path = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path('aligned_112.jpg')
    frame = cv2.imread(str(path))
    if frame is None:
        raise SystemExit(f'Cannot open {path}')
    engine = VisionPipeline(settings.yunet_path, settings.d3_path,
                            score_threshold=settings.yunet_score,
                            min_face_width=settings.min_face_width,
                            min_blur_variance=settings.min_laplacian_var,
                            max_yaw=settings.max_abs_yaw, max_pitch=settings.max_abs_pitch)
    result = engine.process(frame)
    if result is None:
        raise SystemExit('No acceptable face (detector, size, blur or pose gate)')
    cv2.imwrite(str(out), result.bgr112)
    print('SUCCESS:', out, 'shape=', result.bgr112.shape,
          'pose_yaw_pitch_roll=', result.pose, 'detection_score=', result.detection_score)


if __name__ == '__main__':
    main()
