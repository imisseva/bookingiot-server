"""YuNet OpenCV FaceDetectorYN returns bbox [x,y,w,h], 5 keypoints, score."""
import cv2


class YuNet:
    def __init__(self, model_path, score_threshold=0.85):
        self.detector = cv2.FaceDetectorYN.create(
            str(model_path), "", (320, 320), score_threshold, 0.3, 5000)

    def detect(self, image_bgr):
        h, w = image_bgr.shape[:2]
        self.detector.setInputSize((w, h))
        _, faces = self.detector.detect(image_bgr)
        if faces is None or len(faces) == 0:
            return []
        return sorted(faces, key=lambda face: float(face[2] * face[3]), reverse=True)
