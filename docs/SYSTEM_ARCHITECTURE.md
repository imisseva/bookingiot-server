# KIẾN TRÚC HỆ THỐNG (SYSTEM ARCHITECTURE)
### Dự án: SpaceBook Smart Meeting Room IoT

Tài liệu này trình bày chi tiết về cấu trúc hệ thống, kiến trúc tách biệt dịch vụ (Separation of Concerns), mô hình container hóa, kiến trúc mạng truyền thông và giải pháp trí tuệ nhân tạo (AI Face Recognition) nhúng trong hệ thống.

---

## 1. Mô Hình 5 Container Độc Lập (Docker Containerization)

Để đảm bảo hiệu năng cao, khả năng cô lập lỗi và sẵn sàng scale độc lập, hệ thống được cấu hình phân tách thành **5 container riêng biệt** trong [docker-compose.yml](file:///d:/Code%20toi%20chet/Booking_iot/docker-compose.yml):

```mermaid
graph TD
    UserBrowser["Trình duyệt Người dùng / Admin"] -->|HTTP / 8000| WebContainer["Container: spacebook_web (Port 8000)<br>Gunicorn WSGI - Render Web UI"]
    UserBrowser -->|WebSocket / 8001| ApiWsContainer["Container: spacebook_api_ws (Port 8001)<br>Daphne ASGI - Channels & Realtime"]
    RaspberryPi["Mạch Raspberry Pi (Phòng họp)"] -->|REST API / 8001| ApiWsContainer
    RaspberryPi -->|WebSocket IoT / 8001| ApiWsContainer

    WebContainer <-->|Đọc / Ghi SQL| PostgresDB[("Container: spacebook_postgres (Port 5432)<br>PostgreSQL 16 Alpine")]
    ApiWsContainer <-->|Đọc / Ghi SQL| PostgresDB
    CeleryWorker["Container: spacebook_celery<br>Celery Worker Task Queue"] <-->|Đọc / Ghi SQL| PostgresDB

    WebContainer <-->|Push Events / Cache| RedisServer[("Container: spacebook_redis (Port 6379)<br>Redis 7 Alpine Channel Layer")]
    ApiWsContainer <-->|Sub / Channel Layer| RedisServer
    CeleryWorker <-->|Consume Queue| RedisServer
```

### Phân công vai trò từng container:
1. **`spacebook_web` (Port 8000)**:
   - Chạy trên nền máy chủ **Gunicorn (WSGI)** chuẩn với 3 workers song song.
   - Chịu trách nhiệm render toàn bộ giao diện HTML động qua Django Templates, phục vụ các truy vấn HTTP của người dùng, chủ trì cuộc họp và quản trị viên.
   - Nạp file tĩnh độc lập qua WhiteNoise và CDN Bootstrap 5.3.
2. **`spacebook_api_ws` (Port 8001)**:
   - Chạy trên nền máy chủ **Daphne (ASGI)** bất đồng bộ hoàn toàn.
   - Chịu trách nhiệm tiếp nhận toàn bộ các kết nối WebSocket thời gian thực:
     - Kênh thông báo người dùng: `/ws/notifications/`
     - Kênh dữ liệu phòng họp: `/ws/iot/hall/<id>/`
     - Kênh giao tiếp mạch phần cứng: `/ws/iot/node/?key=<api_key>`
   - Phục vụ toàn bộ các REST API đầu cuối cho Raspberry Pi (`/api/iot/face/verify/`, `/api/iot/telemetry/`, `/api/iot/door-exit/`).
3. **`spacebook_redis` (Port 6379)**:
   - Đóng vai trò làm **Channel Layer** (qua thư viện `channels-redis`) làm cầu nối trung gian giữa container Web (8000) và container WebSocket (8001).
   - Khi có sự kiện phát sinh từ phía Web (ví dụ: Admin bấm duyệt phòng, Host bấm mời họp hoặc Host duyệt mở cửa cho người lạ), Web container đẩy message vào Redis channel, Daphne container ngay lập tức broadcast tới trình duyệt của người dùng tương ứng.
   - Đóng vai trò làm **Message Broker** cho Celery Task Queue.
4. **`spacebook_postgres` (Port 5432)**:
   - Hệ quản trị cơ sở dữ liệu quan hệ PostgreSQL 16 Alpine lưu trữ toàn bộ dữ liệu nghiệp vụ: tài khoản, phòng họp, thiết bị, lịch đặt phòng, danh sách mời, vector đặc trưng khuôn mặt (embedding JSON), nhật ký truy cập và dữ liệu cảm biến DHT22.
5. **`spacebook_celery`**:
   - Chạy tiến trình nền Celery Worker, phụ trách các tác vụ tốn thời gian hoặc bất đồng bộ như gửi Email thông báo (SMTP), tổng hợp báo cáo định kỳ.

---

## 2. Kiến Trúc Phân Quyền RBAC (Role-Based Access Control)

Hệ thống thiết kế 3 cấp bậc quyền hạn rõ ràng, đảm bảo tính bảo mật và trải nghiệm trực quan:

```
+---------------------------------------------------------------------------------------+
|                                PHÂN QUYỀN HỆ THỐNG (RBAC)                             |
+-------------------+-----------------------------------+-------------------------------+
| VAI TRÒ (ROLE)    | QUYỀN HẠN TRÊN GIAO DIỆN          | QUYỀN HẠN ĐIỀU KHIỂN THIẾT BỊ |
+-------------------+-----------------------------------+-------------------------------+
| 1. ADMIN          | • Toàn quyền truy cập Admin menu  | • Xem toàn bộ phòng họp       |
|    (Quản trị viên)| • Quản lý Phòng họp (CRUD)        | • Giám sát trạng thái IoT     |
|                   | • Quản lý Thiết bị (Thường vs IoT)| • Xem báo cáo thống kê        |
|                   | • Phê duyệt Lịch họp (Duyệt/Hủy)  | • Quản lý hàng đợi thông báo  |
|                   | • Quản lý Tài khoản (Accounts)    |                               |
+-------------------+-----------------------------------+-------------------------------+
| 2. MEETING HOST   | • Xem thông tin mô tả phòng       | • ĐƯỢC PHÉP ĐIỀU KHIỂN:       |
|    (Người chủ trì)| • Đặt phòng họp mới               |   Chỉ mở khóa trong khung giờ |
|                   | • Mời thành viên & nhận phản hồi  |   họp (trước 15-30 phút và    |
|                   | • Quản lý danh sách điểm danh     |   suốt thời gian diễn ra họp).|
|                   | • Nhận popup cảnh báo người lạ    | • Bấm Mở cửa / Từ chối        |
|                   |   và bấm duyệt mở cửa từ xa       |   cho người lạ tại cửa.       |
+-------------------+-----------------------------------+-------------------------------+
| 3. NORMAL USER    | • Xem danh sách phòng họp         | • KHÔNG CÓ QUYỀN ĐIỀU KHIỂN   |
|    (Thành viên)   | • Click xem chi tiết & mô tả phòng|   (Giao diện điều khiển bị ẩn,|
|                   | • Đặt lịch phòng họp              |   chỉ hiển thị thông tin mô   |
|                   | • Chấp nhận / Từ chối lời mời họp |   tả và tiện ích phòng họp).  |
|                   | • Điểm danh khuôn mặt AI tại cửa  |                               |
+-------------------+-----------------------------------+-------------------------------+
```

---

## 3. Kiến Trúc Nhận Diện Khuôn Mặt AI (AI Face Recognition Pipeline)

Hệ thống loại bỏ hoàn toàn việc chụp ảnh trực tiếp phức tạp trên web, thay vào đó hỗ trợ người dùng **tải ảnh chân dung rõ mặt lên** khi đăng ký hoặc cập nhật hồ sơ:

```mermaid
sequenceDiagram
    autonumber
    actor User as Người dùng (Web)
    participant Django as Django Backend
    participant HF as AI Inference API (Hugging Face ResNet34)
    participant DB as PostgreSQL (face_embedding 512D)

    User->>Django: Đăng ảnh khuôn mặt (JPG/PNG) qua Web form
    Django->>HF: Gửi ảnh sang model ResNet34 trích xuất đặc trưng
    HF-->>Django: Trả về vector embedding 512 chiều (Float array)
    Django->>DB: Lưu vector 512D vào user.face_embedding & set face_enrolled=True
    Django-->>User: Xác nhận đăng ký Face ID thành công!
```

### Thuật toán so khớp tại cửa (Door Verification Algorithm):
1. **Camera tại cửa phòng họp** chụp ảnh người đứng trước cửa và gửi lên REST API `/api/iot/face/verify/`.
2. Backend gửi ảnh lên Hugging Face trích xuất vector đặc trưng $V_{test} \in \mathbb{R}^{512}$.
3. Backend truy vấn các vector ứng viên $V_{user}$ đã đăng ký trong DB và tính toán **Cosine Similarity**:
   $$\text{Similarity}(V_{test}, V_{user}) = \frac{V_{test} \cdot V_{user}}{\|V_{test}\|_2 \|V_{user}\|_2}$$
4. **Ngưỡng quyết định (Threshold Decision)**:
   - Nếu $\text{Similarity} \ge 0.45$: Nhận diện thành công người dùng tương ứng.
   - Nếu $\text{Similarity} < 0.45$: Xác định là **Người lạ (UNKNOWN_FACE)** $\rightarrow$ kích hoạt luồng cảnh báo an ninh thời gian thực tới Người chủ trì.
