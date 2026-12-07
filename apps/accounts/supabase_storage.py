import os
import uuid
import logging
import requests
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)


def get_supabase_credentials():
    url = getattr(settings, 'SUPABASE_URL', '') or os.getenv('SUPABASE_URL', '')
    url = url.rstrip('/')
    key = getattr(settings, 'SUPABASE_SECRET_KEY', '') or os.getenv('SUPABASE_SECRET_KEY', '')
    bucket_employee = getattr(settings, 'SUPABASE_STORAGE_BUCKET_1', '') or os.getenv('SUPABASE_STORAGE_BUCKET_1', 'anh_nhan_vien')
    bucket_stranger = getattr(settings, 'SUPABASE_STORAGE_BUCKET_2', '') or os.getenv('SUPABASE_STORAGE_BUCKET_2', 'anh_nguoi_la')
    bucket_rooms = getattr(settings, 'SUPABASE_STORAGE_BUCKET_ROOMS', '') or os.getenv('SUPABASE_STORAGE_BUCKET_ROOMS', 'phong_hop')
    return {
        'url': url,
        'key': key,
        'bucket_employee': bucket_employee,
        'bucket_stranger': bucket_stranger,
        'bucket_rooms': bucket_rooms,
    }


def upload_to_supabase(bucket_name, file_path, file_data, content_type='image/jpeg'):
    """
    Tải file ảnh lên Supabase Storage qua REST API và trả về Public URL.
    Hỗ trợ cả bytes, UploadedFile, ContentFile.
    """
    creds = get_supabase_credentials()
    base_url = creds['url']
    key = creds['key']

    if not base_url or not key:
        logger.warning("[Supabase Storage] Thiếu SUPABASE_URL hoặc SUPABASE_SECRET_KEY trong cấu hình.")
        return None

    # Lấy bytes dữ liệu
    if hasattr(file_data, 'read'):
        try:
            file_data.seek(0)
            data_bytes = file_data.read()
            file_data.seek(0)
        except Exception:
            data_bytes = file_data.read()
    elif isinstance(file_data, bytes):
        data_bytes = file_data
    else:
        logger.error("[Supabase Storage] Dữ liệu file không hợp lệ (không phải bytes hoặc file-like).")
        return None

    endpoint = f"{base_url}/storage/v1/object/{bucket_name}/{file_path}"
    headers = {
        'Authorization': f'Bearer {key}',
        'apikey': key,
        'Content-Type': content_type,
        'x-upsert': 'true',
    }

    try:
        response = requests.post(endpoint, headers=headers, data=data_bytes, timeout=12)
        if response.status_code in (200, 201):
            public_url = f"{base_url}/storage/v1/object/public/{bucket_name}/{file_path}"
            logger.info(f"[Supabase Storage] Tải lên thành công: {public_url}")
            return public_url
        else:
            logger.error(f"[Supabase Storage] Lỗi upload ({response.status_code}): {response.text}")
            return None
    except Exception as e:
        logger.error(f"[Supabase Storage] Lỗi kết nối khi tải ảnh lên {bucket_name}: {e}")
        return None


def upload_employee_face(file_obj, username, index=1):
    """
    Lưu ảnh chân dung xác thực khuôn mặt nhân viên vào Bucket 1: `anh_nhan_vien`
    """
    creds = get_supabase_credentials()
    bucket = creds['bucket_employee']
    timestamp = int(timezone.now().timestamp())
    file_path = f"{username}/face_{timestamp}_{index}.jpg"
    return upload_to_supabase(bucket, file_path, file_obj, content_type='image/jpeg')


def upload_stranger_snapshot(file_obj_or_bytes, hall_id=None):
    """
    Lưu ảnh chụp camera người lạ quét mặt ở cửa vào Bucket 2: `anh_nguoi_la`
    """
    creds = get_supabase_credentials()
    bucket = creds['bucket_stranger']
    timestamp = int(timezone.now().timestamp())
    rand_id = uuid.uuid4().hex[:6]
    hall_tag = f"hall_{hall_id}" if hall_id else "hall_unknown"
    file_path = f"{hall_tag}/stranger_{timestamp}_{rand_id}.jpg"
    return upload_to_supabase(bucket, file_path, file_obj_or_bytes, content_type='image/jpeg')


def upload_hall_image(file_obj_or_bytes, hall_id=None, filename='cover.jpg'):
    """
    Lưu ảnh phòng họp vào Supabase Storage Bucket: `phong_hop`
    """
    creds = get_supabase_credentials()
    bucket = creds['bucket_rooms']
    timestamp = int(timezone.now().timestamp())
    rand_id = uuid.uuid4().hex[:6]
    hall_tag = f"hall_{hall_id}" if hall_id else "general"
    file_path = f"{hall_tag}/room_{timestamp}_{rand_id}_{filename}"
    return upload_to_supabase(bucket, file_path, file_obj_or_bytes, content_type='image/jpeg')


def delete_supabase_file_by_url(public_url):
    """
    Xóa file trên Supabase Storage dựa theo Public URL (nếu thuộc project hiện tại).
    Không ném ngoại lệ ra ngoài để tránh làm gián đoạn giao dịch DB.
    """
    if not public_url:
        return False
    creds = get_supabase_credentials()
    base_url = creds['url']
    key = creds['key']
    if not base_url or not key:
        return False

    marker = f"{base_url}/storage/v1/object/public/"
    if not public_url.startswith(marker):
        return False

    object_subpath = public_url[len(marker):].lstrip('/')
    if '/' not in object_subpath:
        return False

    endpoint = f"{base_url}/storage/v1/object/{object_subpath}"
    headers = {
        'Authorization': f'Bearer {key}',
        'apikey': key,
    }
    try:
        resp = requests.delete(endpoint, headers=headers, timeout=8)
        return resp.status_code in (200, 204)
    except Exception as e:
        logger.warning(f"[Supabase Storage] Không thể xóa ảnh cũ ({public_url}): {e}")
        return False

