"""Verify bundled ONNX models load without a camera or external server."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cv2
import numpy as np
from config import settings
from vision.yunet import YuNet
from vision.landmark import D3Landmark


def main():
    yu = YuNet(settings.yunet_path)
    print('YuNet loaded; faces from blank image:', len(yu.detect(np.zeros((320, 320, 3), np.uint8))))
    d3 = D3Landmark(settings.d3_path)
    pts, pose, geom = d3.predict(np.zeros((320, 320, 3), np.uint8), (80, 70, 120, 150))
    assert pts.shape == (98, 2) and len(pose) == 3
    print('D3 OK: 98 points + yaw/pitch/roll, square size', geom.side)


if __name__ == '__main__':
    main()
