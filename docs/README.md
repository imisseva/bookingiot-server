# TÀI LIỆU TOÀN DIỆN HỆ THỐNG SPACEBOOK IOT
### Hệ Thống Quản Lý Phòng Họp Thông Minh, Tự Động Hóa IoT & Điểm Danh Nhận Diện Khuôn Mặt AI

Chào mừng bạn đến với bộ tài liệu kỹ thuật toàn diện của dự án **SpaceBook IoT**. Bộ tài liệu này được cấu trúc và tách nhỏ thành từng chuyên đề độc lập, giúp các nhà phát triển, kỹ sư hệ thống và kỹ sư nhúng IoT dễ dàng tra cứu và triển khai.

---

## 📚 Danh Mục Tài Liệu Kỹ Thuật

| STT | Tài liệu | Mô tả chi tiết |
| :---: | :--- | :--- |
| **01** | [SYSTEM_ARCHITECTURE.md](file:///d:/Code%20toi%20chet/Booking_iot/docs/SYSTEM_ARCHITECTURE.md) | **Kiến trúc hệ thống tổng thể**: Mô hình 5 container Docker, phân tách Web WSGI và API/WS ASGI, Redis Channel Layer, AI Inference Pipeline và phân quyền RBAC. |
| **02** | [PROTOCOLS_AND_COMMUNICATION.md](file:///d:/Code%20toi%20chet/Booking_iot/docs/PROTOCOLS_AND_COMMUNICATION.md) | **Các giao thức mạng & Chuẩn giao tiếp**: HTTP/1.1 REST API, WebSockets (RFC 6455), Redis Pub/Sub, Celery Queue, và các giao thức phần cứng IoT (GPIO, PWM, I2C, Ultrasonic). |
| **03** | [FEATURE_FLOWS.md](file:///d:/Code%20toi%20chet/Booking_iot/docs/FEATURE_FLOWS.md) | **Luồng hoạt động từng chức năng cốt lõi**: Đăng ký & Face Enrollment, Đặt & duyệt phòng, Điểm danh AI & tính trễ, Cảnh báo người lạ, Tự động hóa năng lượng, Điều khiển thiết bị theo khung giờ họp. |
| **04** | [DATABASE_DESIGN.md](file:///d:/Code%20toi%20chet/Booking_iot/docs/DATABASE_DESIGN.md) | **Thiết kế Cơ sở dữ liệu & ERD**: Chi tiết các bảng, quan hệ thực thể (Halls, Equipments, IoTDevices, Bookings, Invites, Attendance, AccessEvents, CommandLogs). |
| **05** | [ADMIN_USER_GUIDE.md](file:///d:/Code%20toi%20chet/Booking_iot/docs/ADMIN_USER_GUIDE.md) | **Hướng dẫn Phân quyền & Vận hành**: 4 nhánh quản trị Admin (Phòng, Lịch, Thiết bị Thường vs IoT, Accounts), Giao diện User thường vs Giao diện Người chủ trì. |
| **06** | [RASPBERRY_API_CONTRACT.md](file:///d:/Code%20toi%20chet/Booking_iot/docs/RASPBERRY_API_CONTRACT.md) | **Hợp đồng API & WebSocket cho Raspberry Pi**: Chi tiết Request/Response, mã thiết bị phần cứng, mã lỗi và lệnh JSON điều khiển chốt khóa Servo, Đèn relay, Quạt PWM. |
| **07** | [SETUP_INFRA.md](file:///d:/Code%20toi%20chet/Booking_iot/docs/SETUP_INFRA.md) | **Hướng dẫn Khởi chạy & Triển khai Docker**: Cấu hình biến môi trường, khởi chạy 1 lệnh bằng Docker Compose, giám sát logs và khắc phục sự cố. |

---

## 🛠️ Công Nghệ Nền Tảng (Tech Stack)

```
+-----------------------------------------------------------------------------------+
|                                  SPACEBOOK IOT                                    |
+-------------------------+-------------------------------+-------------------------+
|     FRONTEND LAYER      |        BACKEND SERVICES       |     AI & HARDWARE       |
+-------------------------+-------------------------------+-------------------------+
| • Django Templates      | • Python 3.12 + Django 5.2     | • Hugging Face ResNet34 |
| • Bootstrap 5.3 + Icons | • Gunicorn (WSGI - Web UI)    | • 512D Face Embeddings  |
| • Plus Jakarta Sans     | • Daphne (ASGI - WebSocket)   | • Cosine Metric Match   |
| • Chart.js 4.4 Realtime | • Django Channels 4.2         | • Raspberry Pi 4 / 3B+  |
| • Vanilla JS Modules    | • PostgreSQL 16 Alpine        | • DHT22 Sensor          |
| • Modular CSS System    | • Redis 7 Alpine (Pub/Sub)    | • HC-SR04 Ultrasonic    |
| • Pure Component Toast  | • Celery 5 Worker Queue       | • SG90 / MG996R Servo   |
+-------------------------+-------------------------------+-------------------------+
```
