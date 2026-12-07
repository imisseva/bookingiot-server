# CÁC GIAO THỨC MẠNG & CHUẨN GIAO TIẾP (PROTOCOLS & COMMUNICATION)
### Dự án: SpaceBook Smart Meeting Room IoT

Tài liệu này tổng hợp toàn bộ các giao thức mạng, cấu trúc thông điệp (Payload Data Structures) và chuẩn giao tiếp phần cứng được áp dụng trong toàn hệ thống.

---

## 1. Giao Thức HTTP/1.1 & REST API

Hệ thống sử dụng chuẩn RESTful API qua HTTP/1.1 cho các tác vụ đồng bộ và truyền tải dữ liệu đa phương tiện (ảnh chụp khuôn mặt):

| Phương thức | Endpoint | Nguồn gọi | Mục đích | Headers / Xác thực |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/iot/face/verify/` | Raspberry Pi / Web Demo | Quét khuôn mặt tại cửa để xin mở cửa & điểm danh | `X-Node-Key: <api_key>` hoặc CSRF |
| `POST` | `/api/iot/telemetry/` | Raspberry Pi / Web Demo | Gửi thông số nhiệt độ (°C) & độ ẩm (%) từ DHT22 | `X-Node-Key: <api_key>` hoặc CSRF |
| `POST` | `/api/iot/door-exit/` | Raspberry Pi / Web Demo | Báo hiệu có 1 người đi ra ngoài phòng | `X-Node-Key: <api_key>` hoặc CSRF |
| `POST` | `/access/events/<id>/approve/` | Trình duyệt Chủ trì | Chủ trì bấm "Mở cửa" duyệt cho người lạ vào | Session Cookie + CSRF |
| `POST` | `/access/events/<id>/reject/` | Trình duyệt Chủ trì | Chủ trì bấm "Từ chối" không cho vào phòng | Session Cookie + CSRF |

### Định dạng dữ liệu gửi nhận (Ví dụ Payload):
```json
// POST /api/iot/telemetry/
{
  "hall_id": 1,
  "temperature": 27.5,
  "humidity": 65.0
}

// Phản hồi mẫu từ Backend:
{
  "status": "OK",
  "hall_id": 1,
  "telemetry": {
    "temperature": 27.5,
    "humidity": 65.0,
    "recorded_at": "14:32:05"
  }
}
```

---

## 2. Giao Thức WebSocket (RFC 6455) & Django Channels

WebSocket đảm bảo liên lạc hai chiều (Full-Duplex) với độ trễ dưới 50ms giữa Backend và các Client kết nối. Có **3 kênh WebSocket chính**:

### 2.1. Kênh Thông báo Toàn cục: `ws://<host>:8001/ws/notifications/`
- **Mục tiêu**: Phục vụ trình duyệt của người dùng và quản trị viên nhận thông báo đẩy tức thời (Push Toasts).
- **Các loại Event Types được truyền**:
  - `NEW_BOOKING`: Thông báo cho Admin khi có người đăng ký phòng mới (kèm cờ `conflict: true/false`).
  - `STATUS_UPDATED`: Thông báo cho người đặt khi đơn phòng được Admin Duyệt hoặc Từ chối.
  - `MEETING_INVITE`: Bắn popup mời họp cho thành viên với nút Accept/Decline tức thì.
  - `INVITE_RESPONSE`: Báo cho Chủ trì khi một người bấm Đồng ý hoặc Từ chối tham gia.
  - `STRANGER_ALERT`: Bắn hộp thoại khẩn cấp kèm ảnh chụp camera cửa khi phát hiện người lạ, kèm 2 nút "Mở cửa" và "Từ chối".
  - `ATTENDANCE_CHECKIN`: Báo cho người trong phòng khi có thành viên điểm danh thành công qua Face ID (kèm nhãn Đúng giờ hoặc Đi trễ $N$ phút).

### 2.2. Kênh Giám sát Trực quan Phòng Họp: `ws://<host>:8001/ws/iot/hall/<id>/`
- **Mục tiêu**: Dành cho trang Dashboard chi tiết phòng họp (`/iot/halls/<id>/`).
- **Nội dung broadcast**:
  - `TELEMETRY_UPDATE`: Cập nhật nhiệt độ, độ ẩm lên đồ thị Chart.js theo thời gian thực mà không cần tải lại trang.
  - `OCCUPANCY_UPDATED`: Cập nhật số người hiện tại trong phòng.
  - `DEVICE_STATE_CHANGED`: Cập nhật trạng thái quạt, đèn khi có thao tác điều khiển.

### 2.3. Kênh Giao tiếp Mạch Phần cứng: `ws://<host>:8001/ws/iot/node/?key=<api_key>`
- **Mục tiêu**: Giữ kết nối liên tục (Long-lived connection) giữa Raspberry Pi và Backend.
- **Backend gửi lệnh xuống mạch (Downlink)**:
  ```json
  {
    "type": "EXECUTE_COMMAND",
    "device_code": "door_1",
    "action": "OPEN",
    "duration_seconds": 5
  }
  ```
- **Mạch phản hồi xác nhận (Uplink ACK)**:
  ```json
  {
    "type": "COMMAND_ACK",
    "device_code": "door_1",
    "status": "SUCCESS"
  }
  ```

---

## 3. Giao Thức Redis Pub/Sub & Channel Layer

- Sử dụng thư viện `channels-redis` với giao thức Redis Pub/Sub.
- Giúp tách biệt hoàn toàn máy chủ **Web UI WSGI (Cổng 8000)** và **WebSocket ASGI (Cổng 8001)**:
  - Khi một request HTTP POST gửi tới cổng 8000 (ví dụ Admin bấm Duyệt đơn phòng), code Python gọi `channel_layer.group_send("user_notifications_<user_id>", {...})`.
  - Redis nhận message và đẩy ngay sang tiến trình Daphne ở cổng 8001 để chuyển tiếp xuống WebSocket của trình duyệt người dùng.

---

## 4. Chuẩn Giao Tiếp Phần Cứng & Thiết Bị Nhúng (Hardware IoT Protocols)

Đối với mạch vi điều khiển / máy tính đơn bo Raspberry Pi đặt tại mỗi phòng họp, các chuẩn sau được áp dụng:

```
+---------------------------------------------------------------------------------------+
|                       CHUẨN GIAO TIẾP THIẾT BỊ PHẦN CỨNG IOT                          |
+-------------------+-----------------------+-------------------------------------------+
| THIẾT BỊ          | GIAO THỨC / CHUẨN     | NGUYÊN LÝ HOẠT ĐỘNG                       |
+-------------------+-----------------------+-------------------------------------------+
| Cảm biến DHT22    | Single-Bus Digital    | Giao tiếp 1 dây tín hiệu số (Custom bit-  |
|                   | Protocol (GPIO)       | bang protocol), gửi 40 bit dữ liệu đo     |
|                   |                       | nhiệt độ và độ ẩm chính xác cao.          |
+-------------------+-----------------------+-------------------------------------------+
| Quạt DC mini      | PWM (Pulse Width      | Điều khiển độ rộng xung tần số 1 kHz -    |
|                   | Modulation) qua MOSFET| 25 kHz từ chân GPIO để điều chỉnh tốc độ  |
|                   |                       | quạt mượt mà từ 0% đến 100%.              |
+-------------------+-----------------------+-------------------------------------------+
| Đèn chiếu sáng    | GPIO Digital Output   | Xuất mức logic HIGH (3.3V) hoặc LOW (0V)  |
| (Dãy đèn LED)     | kích Relay 5V         | để đóng/ngắt cuộn hút relay, cấp nguồn    |
|                   |                       | cho hệ thống chiếu sáng AC 220V/DC 12V.   |
+-------------------+-----------------------+-------------------------------------------+
| Chốt khóa Cửa     | PWM Control           | Xung chu kỳ 20ms: Xung 1.5ms (Góc 0° -    |
| (Servo SG90/MG996)| (50 Hz Servo Pulse)   | Khóa cửa), Xung 2.5ms (Góc 90° - Mở cửa). |
+-------------------+-----------------------+-------------------------------------------+
| Cặp cảm biến      | Ultrasonic Echo Time  | Phát xung 10µs vào chân TRIG, đo độ rộng  |
| siêu âm HC-SR04   | of Flight (GPIO)      | xung phản xạ chân ECHO để tính khoảng     |
|                   |                       | cách: $D = \frac{T \times 340}{2}$ (m).   |
+-------------------+-----------------------+-------------------------------------------+
| Camera cửa        | MIPI-CSI / USB V4L2   | Bắt luồng hình ảnh độ phân giải HD 720p,  |
| (Face Recognition)| Video Streaming       | trích xuất khung hình JPG khi có người.   |
+-------------------+-----------------------+-------------------------------------------+
```
