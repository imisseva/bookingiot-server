"""Standalone camera/face-quality debugger. NO UART, MQTT or HTTPS required.

    cd raspberry
    python tools/camera_debug.py                   # Pi desktop OpenCV window
    python tools/camera_debug.py --min-blur 20 --max-yaw 50
"""
import argparse
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cv2
from vision.preview import draw_debug
from config import settings
from vision.camera import Camera
from vision.pipeline import VisionPipeline


def main():
    parser = argparse.ArgumentParser(description='Inspect live YuNet / D3 face detection locally')
    parser.add_argument('--window', action='store_true', help='Legacy option: OpenCV window is now the default')
    parser.add_argument('--scan-period', type=float, default=0.5,
                        help='Seconds between full D3/quality inference (default 0.5)')
    parser.add_argument('--min-blur', type=float, default=settings.min_laplacian_var)
    parser.add_argument('--min-face-width', type=int, default=settings.min_face_width)
    parser.add_argument('--max-yaw', type=float, default=settings.max_abs_yaw)
    parser.add_argument('--max-pitch', type=float, default=settings.max_abs_pitch)
    parser.add_argument('--yunet-score', type=float, default=settings.yunet_score)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    settings.validate(require_endpoints=False)
    pipeline = VisionPipeline(settings.yunet_path, settings.d3_path,
                              score_threshold=args.yunet_score,
                              min_face_width=args.min_face_width,
                              min_blur_variance=args.min_blur,
                              max_yaw=args.max_yaw, max_pitch=args.max_pitch)
    camera = Camera(settings.camera_source, settings.camera_width,
                    settings.camera_height, settings.camera_fps, settings.camera_backend)
    import os
    if os.name == 'posix' and not (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
        camera.close()
        raise RuntimeError('OpenCV requires a Raspberry Pi desktop session, not headless SSH')
    cv2.namedWindow('Smart Room - Live face quality', cv2.WINDOW_NORMAL)
    print('OpenCV window: press q or Esc to exit')
    last = float('-inf')
    diag = None
    status = 'Waiting for first scan'
    try:
        while True:
            frame = camera.read()
            if frame is None:
                time.sleep(0.1)
                continue
            now = time.monotonic()
            if now - last >= args.scan_period:
                _, diag = pipeline.process_with_diagnostics(frame)
                status = f"LOCAL ONLY - {diag['status']}"
                print(status, 'score=', diag.get('score'), 'blur=', diag.get('blur'),
                      'pose=', diag.get('pose'))
                last = now
            image = draw_debug(frame, diag, status)
            cv2.imshow('Smart Room - Live face quality', image)
            if cv2.waitKey(1) & 0xff in (ord('q'), 27):
                break
    except KeyboardInterrupt:
        pass
    finally:
        camera.close()
        cv2.destroyAllWindows()


if __name__ == '__main__':
    main()
