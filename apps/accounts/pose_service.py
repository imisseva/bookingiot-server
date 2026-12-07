"""
Thuật toán xác định 3 góc khuôn mặt (Chính diện / Quay trái / Quay phải) phía Backend.
Sử dụng MediaPipe FaceLandmarker (478 điểm mốc 3D + ma trận biến đổi 3D Facial Transformation Matrix)
kết hợp tỉ lệ đối xứng hình học mũi–má để ước lượng góc quay đầu (Yaw) chính xác trước khi gửi lên Hugging Face.
"""

import io
import math
import os
import threading
import urllib.request

import numpy as np
from PIL import Image, ImageOps


MODEL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'models_data')
MODEL_PATH = os.path.join(MODEL_DIR, 'face_landmarker.task')
MODEL_DOWNLOAD_URL = (
    'https://storage.googleapis.com/mediapipe-models/face_landmarker/'
    'face_landmarker/float16/1/face_landmarker.task'
)

_LANDMARKER = None
_LANDMARKER_LOCK = threading.Lock()

# Ngưỡng góc Yaw (độ) để phân loại Chính diện / Quay trái / Quay phải
FRONT_MAX_YAW_DEG = 14.0
SIDE_MIN_YAW_DEG = 13.0
SIDE_MAX_YAW_DEG = 70.0


class FacePoseError(Exception):
    """Ngoại lệ khi ảnh không đạt yêu cầu 3 góc khuôn mặt (Chính diện, Trái, Phải)."""
    pass


def _ensure_model_file():
    if os.path.exists(MODEL_PATH) and os.path.getsize(MODEL_PATH) > 100_000:
        return MODEL_PATH
    os.makedirs(MODEL_DIR, exist_ok=True)
    urllib.request.urlretrieve(MODEL_DOWNLOAD_URL, MODEL_PATH)
    return MODEL_PATH


def _get_face_landmarker():
    global _LANDMARKER
    with _LANDMARKER_LOCK:
        if _LANDMARKER is None:
            import mediapipe as mp
            model_file = _ensure_model_file()
            base_options = mp.tasks.BaseOptions(model_asset_path=model_file)
            options = mp.tasks.vision.FaceLandmarkerOptions(
                base_options=base_options,
                running_mode=mp.tasks.vision.RunningMode.IMAGE,
                num_faces=2,
                min_face_detection_confidence=0.45,
                min_face_presence_confidence=0.45,
                output_facial_transformation_matrixes=True,
                output_face_blendshapes=False,
            )
            _LANDMARKER = mp.tasks.vision.FaceLandmarker.create_from_options(options)
        return _LANDMARKER


def _read_image_rgb(file_or_bytes):
    """Đọc ảnh (bytes hoặc Django UploadedFile), tự xoay đúng hướng EXIF và chuyển sang mảng RGB numpy."""
    if isinstance(file_or_bytes, (bytes, bytearray)):
        raw = bytes(file_or_bytes)
    else:
        raw = file_or_bytes.read()
        if hasattr(file_or_bytes, 'seek'):
            file_or_bytes.seek(0)

    try:
        pil_img = Image.open(io.BytesIO(raw))
        pil_img = ImageOps.exif_transpose(pil_img)
        pil_img = pil_img.convert('RGB')
        # Thu nhỏ ảnh quá lớn để tăng tốc độ nhận diện nhưng vẫn giữ độ chính xác landmark
        max_dim = 1024
        if max(pil_img.size) > max_dim:
            pil_img.thumbnail((max_dim, max_dim))
        return np.ascontiguousarray(np.array(pil_img, dtype=np.uint8))
    except Exception as exc:
        raise FacePoseError(f"File ảnh không hợp lệ hoặc bị hỏng: {exc}")


def _extract_yaw_from_matrix(mat4x4):
    """
    Trích xuất góc Yaw (độ) từ ma trận xoay 3D 4x4 của MediaPipe FaceLandmarker.
    Yaw âm: mặt quay sang 1 phía; Yaw dương: mặt quay sang phía đối diện; Yaw ~ 0: nhìn thẳng.
    """
    R = np.asarray(mat4x4, dtype=np.float64)[:3, :3]
    # Sử dụng phân rã góc Euler YXZ / ZYX chuẩn cho camera coordinate system
    sy = math.sqrt(R[0, 0] * R[0, 0] + R[1, 0] * R[1, 0])
    if sy > 1e-6:
        yaw_rad = math.atan2(-R[2, 0], sy)
    else:
        yaw_rad = math.atan2(-R[2, 0], sy)
    return math.degrees(yaw_rad)


def _extract_yaw_from_pnp(landmarks, img_w, img_h):
    """
    Dự phòng: Giải bài toán 3D-2D PnP (cv2.solvePnP) từ 6 điểm mốc khuôn mặt chuẩn.
    """
    import cv2
    model_points = np.array([
        (0.0, 0.0, 0.0),          # Đầu mũi (1)
        (0.0, -330.0, -65.0),     # Cằm (152)
        (-225.0, 170.0, -135.0),  # Đuôi mắt trái (33)
        (225.0, 170.0, -135.0),   # Đuôi mắt phải (263)
        (-150.0, -150.0, -125.0), # Khóe miệng trái (61)
        (150.0, -150.0, -125.0),  # Khóe miệng phải (291)
    ], dtype=np.float64)

    idx_list = [1, 152, 33, 263, 61, 291]
    image_points = np.array([
        (landmarks[i].x * img_w, landmarks[i].y * img_h) for i in idx_list
    ], dtype=np.float64)

    focal_length = float(img_w)
    center = (img_w / 2.0, img_h / 2.0)
    camera_matrix = np.array([
        [focal_length, 0, center[0]],
        [0, focal_length, center[1]],
        [0, 0, 1],
    ], dtype=np.float64)
    dist_coeffs = np.zeros((4, 1), dtype=np.float64)

    ok, rot_vec, _ = cv2.solvePnP(model_points, image_points, camera_matrix, dist_coeffs, flags=cv2.SOLVEPNP_ITERATIVE)
    if not ok:
        return 0.0
    rmat, _ = cv2.Rodrigues(rot_vec)
    angles, _, _, _, _, _ = cv2.RQDecomp3x3(rmat)
    return float(angles[1])


def analyze_face_pose(file_or_bytes, label="Ảnh"):
    """
    Phân tích 1 ảnh khuôn mặt và trả về:
    {
        'yaw': float (độ),
        'nose_ratio': float (0..1, chính diện ~0.5),
        'pose': 'FRONT' | 'LEFT' | 'RIGHT',
    }
    """
    rgb = _read_image_rgb(file_or_bytes)
    img_h, img_w = rgb.shape[:2]

    import mediapipe as mp
    landmarker = _get_face_landmarker()
    mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
    result = landmarker.detect(mp_image)

    if not result.face_landmarks:
        raise FacePoseError(f"{label}: Không phát hiện thấy khuôn mặt rõ ràng trong ảnh. Vui lòng chụp đủ sáng và rõ mặt.")

    if len(result.face_landmarks) > 1:
        raise FacePoseError(f"{label}: Phát hiện có hơn 1 khuôn mặt trong khung hình. Vui lòng chỉ chụp 1 người duy nhất.")

    lm = result.face_landmarks[0]

    # 1. Tính góc Yaw từ ma trận 3D của MediaPipe (hoặc fallback solvePnP)
    if result.facial_transformation_matrixes:
        yaw_deg = _extract_yaw_from_matrix(result.facial_transformation_matrixes[0])
    else:
        yaw_deg = _extract_yaw_from_pnp(lm, img_w, img_h)

    # 2. Tính tỉ lệ đối xứng hình học mũi - 2 bên má (landmark 1: mũi, 234: má trái ảnh, 454: má phải ảnh)
    nose_x = float(lm[1].x)
    left_cheek_x = float(lm[234].x)
    right_cheek_x = float(lm[454].x)
    face_width = abs(right_cheek_x - left_cheek_x)
    if face_width < 1e-4:
        raise FacePoseError(f"{label}: Khuôn mặt quá nhỏ hoặc bị che khuất.")

    nose_ratio = (nose_x - min(left_cheek_x, right_cheek_x)) / face_width

    # 3. Phân loại hướng mặt
    if abs(yaw_deg) <= FRONT_MAX_YAW_DEG and 0.37 <= nose_ratio <= 0.63:
        pose = 'FRONT'
    elif yaw_deg < 0:
        pose = 'LEFT'
    else:
        pose = 'RIGHT'

    return {
        'yaw': round(yaw_deg, 1),
        'nose_ratio': round(nose_ratio, 3),
        'pose': pose,
    }


def validate_three_angle_faces(front_file, left_file, right_file):
    """
    Xác thực bộ 3 ảnh bắt buộc: Chính diện, Quay trái, Quay phải.
    - Ảnh Chính diện: góc |yaw| <= 14° (nhìn thẳng vào camera).
    - Ảnh Quay trái & Quay phải: mỗi ảnh phải nghiêng rõ (|yaw| >= 13° và <= 70°)
      VÀ 2 ảnh phải quay về 2 phía ĐỐI DIỆN nhau (hỗ trợ cả camera selfie lật gương).
    Trả về dict kết quả đo 3 góc nếu hợp lệ, hoặc raise FacePoseError với thông báo chi tiết.
    """
    front_res = analyze_face_pose(front_file, label="Ảnh 1 (Chính diện)")
    left_res = analyze_face_pose(left_file, label="Ảnh 2 (Quay trái)")
    right_res = analyze_face_pose(right_file, label="Ảnh 3 (Quay phải)")

    errors = []

    # 1. Kiểm tra ảnh chính diện
    if front_res['pose'] != 'FRONT':
        errors.append(
            f"Ảnh 1 (Chính diện) chưa nhìn thẳng (góc nghiêng hiện tại: {front_res['yaw']:+.1f}°, yêu cầu trong khoảng ±{FRONT_MAX_YAW_DEG:.0f}°)."
        )

    # 2. Kiểm tra ảnh quay trái đủ góc nghiêng
    if abs(left_res['yaw']) < SIDE_MIN_YAW_DEG:
        errors.append(
            f"Ảnh 2 (Quay trái) chưa quay đủ góc (đo được {left_res['yaw']:+.1f}°, cần nghiêng ít nhất {SIDE_MIN_YAW_DEG:.0f}°)."
        )
    elif abs(left_res['yaw']) > SIDE_MAX_YAW_DEG:
        errors.append(
            f"Ảnh 2 (Quay trái) quay quá gắt ({left_res['yaw']:+.1f}°), hãy quay nhẹ khoảng 20°–40° để thấy rõ khuôn mặt."
        )

    # 3. Kiểm tra ảnh quay phải đủ góc nghiêng
    if abs(right_res['yaw']) < SIDE_MIN_YAW_DEG:
        errors.append(
            f"Ảnh 3 (Quay phải) chưa quay đủ góc (đo được {right_res['yaw']:+.1f}°, cần nghiêng ít nhất {SIDE_MIN_YAW_DEG:.0f}°)."
        )
    elif abs(right_res['yaw']) > SIDE_MAX_YAW_DEG:
        errors.append(
            f"Ảnh 3 (Quay phải) quay quá gắt ({right_res['yaw']:+.1f}°), hãy quay nhẹ khoảng 20°–40° để thấy rõ khuôn mặt."
        )

    # 4. Kiểm tra Ảnh 2 và Ảnh 3 phải quay ngược chiều nhau (1 bên trái, 1 bên phải)
    if (
        abs(left_res['yaw']) >= SIDE_MIN_YAW_DEG
        and abs(right_res['yaw']) >= SIDE_MIN_YAW_DEG
        and (left_res['yaw'] * right_res['yaw'] >= 0)
    ):
        errors.append(
            f"Ảnh 2 ({left_res['yaw']:+.1f}°) và Ảnh 3 ({right_res['yaw']:+.1f}°) đang quay CÙNG MỘT PHÍA! "
            f"Vui lòng tải lên 1 ảnh quay sang trái và 1 ảnh quay sang phải đối xứng nhau."
        )

    if errors:
        raise FacePoseError(" ".join(errors))

    return {
        'front': front_res,
        'left': left_res,
        'right': right_res,
    }
