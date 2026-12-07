import hashlib
import base64
import io
import numpy as np
import requests
from PIL import Image, ImageOps
from django.conf import settings
from .models import FaceProfile


def _normalize_raw_image_bytes(raw_bytes, max_dim=1024):
    """
    Chuẩn hóa ảnh chụp từ điện thoại/máy tính trước khi gửi lên Hugging Face (`crop_face=True`):
    - Xoay đúng chiều theo EXIF Orientation (tránh ảnh điện thoại bị nằm ngang khiến detector không thấy mặt).
    - Chuyển về RGB và thu gọn tối đa 1024px để detector nhận diện chuẩn & nhanh hơn.
    """
    try:
        img = Image.open(io.BytesIO(raw_bytes))
        img = ImageOps.exif_transpose(img)
        img = img.convert('RGB')
        if max(img.size) > max_dim:
            img.thumbnail((max_dim, max_dim))
        out = io.BytesIO()
        img.save(out, format='JPEG', quality=92)
        return out.getvalue()
    except Exception:
        return raw_bytes


class FaceExtractionError(Exception):
    """Ngoại lệ khi không trích xuất được vector khuôn mặt từ ảnh."""
    pass


def normalize_l2(vec):
    """Chuẩn hóa vector L2 về độ dài đơn vị (norm = 1.0)."""
    arr = np.asarray(vec, dtype=np.float32).flatten()
    norm = np.linalg.norm(arr)
    if norm > 1e-12:
        arr = arr / norm
    return arr.tolist()


def cosine_similarity(vec_a, vec_b):
    """
    Tính độ tương đồng Cosine giữa 2 vector 512 chiều:
    cos(theta) = (A . B) / (||A|| * ||B||)
    """
    a = np.asarray(vec_a, dtype=np.float32).flatten()
    b = np.asarray(vec_b, dtype=np.float32).flatten()
    if a.shape != b.shape or a.size == 0:
        return 0.0
    norm_a = np.linalg.norm(a)
    norm_b = np.linalg.norm(b)
    if norm_a < 1e-12 or norm_b < 1e-12:
        return 0.0
    return float(np.dot(a, b) / (norm_a * norm_b))


def generate_deterministic_vector(seed_text, dim=512):
    """
    Sinh vector 512 chiều chuẩn hóa L2 từ chuỗi hạt giống (dùng cho dữ liệu mẫu Seed & Giả lập).
    """
    digest = hashlib.sha256(seed_text.encode('utf-8')).digest()
    seed_int = int.from_bytes(digest[:8], 'big') % (2**32 - 1)
    rng = np.random.RandomState(seed_int)
    raw = rng.randn(dim).astype(np.float32)
    return normalize_l2(raw)


def decode_base64_image(data_url, index=0):
    """Chuyển chuỗi Base64 DataURL từ Webcam thành tuple (filename, bytes, content_type)."""
    if ',' in data_url:
        header, encoded = data_url.split(',', 1)
    else:
        encoded = data_url
    img_bytes = base64.b64decode(encoded)
    return (f"face_{index}.jpg", img_bytes, "image/jpeg")


def _extract_vector_from_response(resp):
    """Đọc mảng 512 float từ phản hồi JSON của Hugging Face Space."""
    if resp.status_code == 200:
        data = resp.json()
        vec = None
        if isinstance(data, dict):
            vec = data.get('vector') or data.get('embedding') or data.get('profile')
        elif isinstance(data, list):
            vec = data
        if not vec or not isinstance(vec, list):
            raise FaceExtractionError("Phản hồi từ Hugging Face không chứa trường 'vector' hợp lệ.")
        return normalize_l2(vec)
    else:
        detail = "Không tìm thấy khuôn mặt hợp lệ trong ảnh."
        try:
            err_json = resp.json()
            if isinstance(err_json, dict) and 'detail' in err_json:
                detail = str(err_json['detail'])
        except Exception:
            pass
        raise FaceExtractionError(detail)


def extract_profile_embedding(image_tuples, crop_face=True):
    """
    Gửi 1-5 ảnh khuôn mặt (từ Web đăng ký 3 góc: chính diện, trái, phải) lên Hugging Face
    endpoint duy nhất (`FACE_EMBEDDING_URL`) để nhận về 1 vector profile 512 chiều.
    - `crop_face=True` (mặc định khi Web gửi ảnh gốc chưa cắt): Hugging Face tự cắt & align 112x112 rồi embedding.
    - `crop_face=False` (khi Raspberry Pi đã tự cắt & align 112x112): Hugging Face bỏ qua bước cắt, chỉ embedding.
    """
    url = getattr(settings, 'FACE_EMBEDDING_URL', 'https://ghuy0112-posedetection.hf.space/extract_profile')
    timeout = getattr(settings, 'FACE_API_TIMEOUT', 20)

    files_payload = []
    for item in image_tuples[:5]:
        if isinstance(item, tuple):
            fname, content, ctype = item[0], item[1], (item[2] if len(item) > 2 else 'image/jpeg')
            if crop_face and isinstance(content, (bytes, bytearray)):
                content = _normalize_raw_image_bytes(bytes(content))
                ctype = 'image/jpeg'
            files_payload.append(('files', (fname, content, ctype)))
        else:
            content = item.read()
            if hasattr(item, 'seek'):
                item.seek(0)
            if crop_face:
                content = _normalize_raw_image_bytes(content)
            files_payload.append(('files', (getattr(item, 'name', 'face.jpg'), content, 'image/jpeg')))

    if not files_payload:
        raise FaceExtractionError("Vui lòng cung cấp ít nhất 1 ảnh khuôn mặt.")

    crop_str = 'true' if crop_face else 'false'
    try:
        resp = requests.post(
            url,
            files=files_payload,
            data={'crop_face': crop_str},
            params={'crop_face': crop_str},
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise FaceExtractionError(f"Không thể kết nối tới máy chủ nhận diện khuôn mặt AI: {exc}")

    return _extract_vector_from_response(resp)


def extract_single_embedding(image_file_or_bytes, filename="capture.jpg", crop_face=False):
    """
    Gửi 1 ảnh chụp từ Raspberry Pi lên cùng endpoint Hugging Face (`FACE_EMBEDDING_URL`).
    - Mặc định `crop_face=False`: Raspberry Pi đã crop & align 112x112 sẵn -> Hugging Face chỉ embedding.
    """
    if isinstance(image_file_or_bytes, (bytes, bytearray)):
        file_tuple = (filename, bytes(image_file_or_bytes), 'image/jpeg')
    else:
        content = image_file_or_bytes.read()
        if hasattr(image_file_or_bytes, 'seek'):
            image_file_or_bytes.seek(0)
        file_tuple = (getattr(image_file_or_bytes, 'name', filename), content, 'image/jpeg')

    return extract_profile_embedding([file_tuple], crop_face=crop_face)


def match_face_vector(query_vector, threshold=None, margin=None, exclude_user_id=None):
    """
    So khớp vector khuôn mặt với toàn bộ FaceProfile trong cơ sở dữ liệu bằng Cosine Similarity:
    - Mở cửa khi:
      1. `best_similarity >= FACE_COSINE_THRESHOLD` (mặc định 0.45)
      2. `best_similarity - second_best_similarity >= FACE_COSINE_MARGIN` (mặc định 0.05)
    """
    if threshold is None:
        threshold = getattr(settings, 'FACE_COSINE_THRESHOLD', 0.45)
    if margin is None:
        margin = getattr(settings, 'FACE_COSINE_MARGIN', 0.05)

    profiles_qs = FaceProfile.objects.select_related('user').all()
    if exclude_user_id:
        profiles_qs = profiles_qs.exclude(user_id=exclude_user_id)

    scored = []
    for profile in profiles_qs:
        if not profile.vector:
            continue
        sim = cosine_similarity(query_vector, profile.vector)
        scored.append((profile.user, sim))

    if not scored:
        return {
            'matched': False,
            'user': None,
            'best_candidate': None,
            'similarity': 0.0,
            'second_similarity': 0.0,
            'margin': 0.0,
        }

    # Sắp xếp giảm dần theo điểm tương đồng Cosine
    scored.sort(key=lambda x: x[1], reverse=True)
    best_user, best_sim = scored[0]
    second_sim = scored[1][1] if len(scored) > 1 else 0.0
    diff_margin = best_sim - second_sim

    is_matched = (best_sim >= threshold) and (len(scored) == 1 or diff_margin >= margin)

    return {
        'matched': is_matched,
        'user': best_user if is_matched else None,
        'best_candidate': best_user,
        'similarity': round(best_sim, 4),
        'second_similarity': round(second_sim, 4),
        'margin': round(diff_margin, 4),
    }
