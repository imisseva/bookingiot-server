import time
import random
from django.core.management.base import BaseCommand
from django.test import Client
from apps.halls.models import Hall
from apps.iot.automation import ensure_hall_iot_setup


class Command(BaseCommand):
    help = 'Trình giả lập mạch Raspberry Pi gửi cảm biến DHT, quét mặt mở cửa và sự kiện ra khỏi phòng'

    def add_arguments(self, parser):
        parser.add_argument('--hall', type=int, default=1, help='ID của phòng họp cần giả lập')
        parser.add_argument('--user', type=str, default='nhanvien', help='Username giả lập quét mặt ở cửa')
        parser.add_argument('--stranger', action='store_true', help='Giả lập quét mặt người lạ')

    def handle(self, *args, **options):
        hall_id = options['hall']
        hall = Hall.objects.filter(id=hall_id).first() or Hall.objects.first()
        if not hall:
            self.stdout.write(self.style.ERROR("Chưa có phòng họp nào. Hãy chạy `python manage.py seed_data` trước."))
            return

        node, _ = ensure_hall_iot_setup(hall)
        client = Client()
        headers = {'HTTP_X_NODE_KEY': node.api_key, 'HTTP_ACCEPT': 'application/json'}

        self.stdout.write(self.style.SUCCESS(
            f"=== BẮT ĐẦU GIẢ LẬP RASPBERRY PI NODE: {node.name} ({hall.name}) ==="
        ))
        self.stdout.write(f"API Key: {node.api_key}")

        # 1. Lấy cấu hình thiết bị khi khởi động
        res_cfg = client.get('/api/iot/node/config/', **headers)
        self.stdout.write(f"[1] Đồng bộ cấu hình thiết bị (GET /api/iot/node/config/): HTTP {res_cfg.status_code}")

        # 2. Gửi dữ liệu cảm biến DHT22
        temp = round(random.uniform(27.0, 31.5), 1)
        hum = round(random.uniform(58.0, 72.0), 1)
        res_dht = client.post(
            '/api/iot/telemetry/',
            data={'temperature': temp, 'humidity': hum, 'distance_cm': 45.0},
            **headers
        )
        self.stdout.write(f"[2] Gửi dữ liệu cảm biến DHT ({temp}°C, {hum}%): {res_dht.json()}")

        # 3. Giả lập siêu âm phát hiện người -> Camera chụp ảnh gửi xác thực khuôn mặt
        if options['stranger']:
            res_face = client.post(
                '/api/iot/face/verify/',
                data={'sim_mode': 'stranger'},
                **headers
            )
            self.stdout.write(self.style.WARNING(f"[3] Quét mặt NGƯỜI LẠ: {res_face.json()}"))
        else:
            uname = options['user']
            res_face = client.post(
                '/api/iot/face/verify/',
                data={'sim_mode': 'user', 'sim_username': uname},
                **headers
            )
            self.stdout.write(self.style.SUCCESS(f"[3] Quét mặt thành viên '{uname}': {res_face.json()}"))

        self.stdout.write(self.style.SUCCESS("=== HOÀN TẤT CHU KỲ GIẢ LẬP RASPBERRY PI ==="))
