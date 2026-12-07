# HƯỚNG DẪN CHẠY HỆ THỐNG SPACEBOOK IOT BẰNG DOCKER & LOCAL
*(Kiến trúc tách biệt: Container Web UI riêng + Container API/WebSocket riêng + PostgreSQL 16 + Redis 7 + Celery)*

Tài liệu này hướng dẫn bạn và các thành viên trong nhóm khởi chạy toàn bộ sản phẩm **SpaceBook Smart Meeting Room IoT** chỉ bằng **1 lệnh Docker duy nhất**.

---

## 1. Sơ Đồ 5 Container Tách Biệt Trong `docker-compose.yml`

Hệ thống trong **[docker-compose.yml](file:///d:/Code%20toi%20chet/Booking_iot/docker-compose.yml)** được tách thành **5 container độc lập**:

| Tên Container | Vai trò | Cổng (Port) | Công nghệ |
| :--- | :--- | :--- | :--- |
| **`spacebook_web`** | **Giao diện Web (Web UI)** dành cho User, Chủ trì & Admin | **`8000`** (`http://localhost:8000`) | Gunicorn (WSGI) |
| **`spacebook_api_ws`** | **Backend REST API & WebSocket Server** dành cho Raspberry Pi & Realtime | **`8001`** (`http://localhost:8001` & `ws://localhost:8001`) | Daphne (ASGI) + Django Channels |
| **`spacebook_celery`** | **Celery Worker** xử lý hàng đợi gửi Email & tác vụ ngầm | *(Chạy ngầm)* | Celery 5 |
| **`spacebook_postgres`** | **Cơ sở dữ liệu chính** lưu trữ đồng bộ cho cả Web & API | **`5432`** | PostgreSQL 16 Alpine |
| **`spacebook_redis`** | **Message Broker & Channel Layer** kết nối tức thời giữa Web (8000) và API/WS (8001) | **`6379`** | Redis 7 Alpine |

---

## 2. Hướng Dẫn Chạy Bằng Docker (Dành Cho Bạn & Cả Nhóm)

### Bước 1: Mở phần mềm **Docker Desktop** trên máy tính
Đảm bảo Docker Desktop đang ở trạng thái **Running**.

### Bước 2: Chạy duy nhất 1 lệnh tại thư mục dự án
```bash
docker compose up --build
```
*(Hoặc thêm `-d` nếu muốn chạy ngầm: `docker compose up -d --build`)*

### Bước 3: Truy cập sử dụng theo từng cổng:
- 🌐 **Giao diện Web cho Người dùng & Admin**: Mở trình duyệt tại **http://localhost:8000**
  *(Giao diện Web ở cổng `8000` sẽ tự động mở kết nối WebSocket sang container `spacebook_api_ws` ở cổng `8001` thông qua biến `SPLIT_SERVICES=True`!)*
- 🔌 **Cổng API & WebSocket cho Mạch Raspberry Pi**: Kết nối vào cổng **`8001`**:
  - REST API Quét mặt mở cửa: `POST http://<IP_Server>:8001/api/iot/face/verify/`
  - REST API Cảm biến DHT: `POST http://<IP_Server>:8001/api/iot/telemetry/`
  - REST API Cửa ra: `POST http://<IP_Server>:8001/api/iot/door-exit/`
  - WebSocket Nhận lệnh điều khiển: `ws://<IP_Server>:8001/ws/iot/node/?key=<api_key>`

---

## 3. Các Lệnh Docker Hữu Ích Cho Nhóm

- **Xem log riêng của từng container (`web` hoặc `api_ws`)**:
  ```bash
  docker compose logs -f web
  docker compose logs -f api_ws
  ```
- **Chạy trình giả lập Raspberry Pi**:
  ```bash
  docker compose exec api_ws python manage.py simulate_rasp --hall 1 --user nhanvien
  docker compose exec api_ws python manage.py simulate_rasp --hall 1 --stranger
  ```
- **Tắt hệ thống**:
  ```bash
  docker compose down
  ```
