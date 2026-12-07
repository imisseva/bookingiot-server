# THIẾT KẾ CƠ SỞ DỮ LIỆU & MÔ HÌNH THỰC THỂ (DATABASE DESIGN & ERD)
### Dự án: SpaceBook Smart Meeting Room IoT

Hệ thống sử dụng cơ sở dữ liệu quan hệ **PostgreSQL 16**. Toàn bộ cấu trúc thực thể, quan hệ khóa ngoại (Foreign Keys) và trường dữ liệu được thiết kế tối ưu hóa cho truy vấn thời gian thực và xử lý AI vector.

---

## 1. Sơ Đồ Quan Hệ Thực Thể (Entity Relationship Diagram - ERD)

```mermaid
erDiagram
    User ||--o{ Booking : "chủ trì"
    User ||--o{ MeetingInvite : "được mời"
    User ||--o{ AttendanceRecord : "điểm danh"
    User ||--o{ AccessEvent : "khớp nhận diện"

    Hall ||--o{ Booking : "được đặt"
    Hall ||--o{ Equipment : "chứa thiết bị thường"
    Hall ||--o| RaspberryNode : "gắn mạch IoT"
    Hall ||--o{ TelemetryLog : "ghi nhận môi trường"

    RaspberryNode ||--o{ IoTDevice : "quản lý phần cứng"
    IoTDevice ||--o{ IoTCommandLog : "nhận lệnh"

    Booking ||--o{ MeetingInvite : "chứa danh sách mời"
    Booking ||--o{ AttendanceRecord : "quản lý điểm danh"
    Booking ||--o{ AccessEvent : "lịch sử quét cửa"
```

---

## 2. Chi Tiết Các Bảng & Mô Hình Dữ Liệu (Model Schemas)

### 2.1. Bảng `accounts_user` (Tài khoản người dùng & Face ID)
*Quản lý danh tính, phân quyền hệ thống và vector đặc trưng khuôn mặt AI.*

| Tên trường | Kiểu dữ liệu | Ràng buộc | Ý nghĩa |
| :--- | :--- | :--- | :--- |
| `id` | BigAutoField | Primary Key | Khóa chính tự tăng |
| `username` | VarChar(150) | Unique | Tên đăng nhập hệ thống |
| `email` | VarChar(254) | Unique | Địa chỉ Email nhận thông báo |
| `fullname` | VarChar(255) | Not Null | Họ và tên đầy đủ |
| `role` | VarChar(20) | Default: 'User' | Vai trò: `Admin`, `User` |
| `face_enrolled`| Boolean | Default: False | Đã đăng ký khuôn mặt AI hay chưa |
| `face_embedding`| JSONB / Text | Nullable | **Mảng 512 số thực** đặc trưng khuôn mặt ResNet34 |
| `avatar` | VarChar(100) | Nullable | Đường dẫn ảnh đại diện / ảnh khuôn mặt |

---

### 2.2. Bảng `halls_hall` (Phòng họp)
*Quản lý thông tin vật lý của từng phòng họp.*

| Tên trường | Kiểu dữ liệu | Ràng buộc | Ý nghĩa |
| :--- | :--- | :--- | :--- |
| `id` | BigAutoField | Primary Key | Khóa chính |
| `name` | VarChar(255) | Not Null | Tên phòng họp (Ví dụ: Phòng Hội nghị A1) |
| `capacity` | Integer | Not Null | Sức chứa tối đa số người |
| `location` | VarChar(255) | Not Null | Vị trí (Tầng, Khu vực) |
| `description` | Text | Nullable | Mô tả chi tiết và tiện ích phòng |
| `status` | VarChar(50) | Default: 'Được sử dụng' | Trạng thái: `Được sử dụng`, `Đang bảo trì` |
| `current_occupancy` | Integer | Default: 0 | **Sĩ số thực tế hiện tại** số người đang trong phòng |

---

### 2.3. Bảng `equipments_equipment` (Thiết bị thông thường)
*Lưu trữ các thiết bị văn phòng truyền thống trong phòng họp (Nhánh thiết bị 1).*

| Tên trường | Kiểu dữ liệu | Ràng buộc | Ý nghĩa |
| :--- | :--- | :--- | :--- |
| `id` | BigAutoField | Primary Key | Khóa chính |
| `hall_id` | BigInt | Foreign Key (Hall) | Thuộc về phòng họp nào |
| `name` | VarChar(255) | Not Null | Tên thiết bị (Máy chiếu Sony, Bảng trắng 3M, Loa Mic Jabra) |
| `type` | VarChar(100) | Not Null | Loại thiết bị (Máy chiếu, Âm thanh, Bàn ghế, ...) |
| `status` | Boolean | Default: True | Tình trạng: `True` (Tốt) / `False` (Hỏng/Bảo trì) |

---

### 2.4. Bảng `iot_raspberrynode` & `iot_iotdevice` (Hệ thống thiết bị IoT)
*Quản lý mạch nhúng và các thiết bị ngoại vi thông minh (Nhánh thiết bị 2).*

**Bảng `iot_raspberrynode`**:
- `hall_id` (OneToOne Hall): Gắn 1 mạch với 1 phòng họp.
- `api_key` (VarChar 64, Unique): Mã định danh bí mật xác thực API/WebSocket.
- `is_online` (Boolean): Trạng thái kết nối trực tuyến của mạch.
- `last_heartbeat` (DateTime): Thời điểm gửi tín hiệu sống gần nhất.

**Bảng `iot_iotdevice`**:
- `node_id` (ForeignKey RaspberryNode): Thuộc mạch điều khiển nào.
- `code` (VarChar 50): Mã định danh phần cứng (`light_1`, `light_2`, `fan_1`, `door_1`, `dht_1`).
- `device_type` (VarChar 30): `LIGHT`, `FAN_DC`, `DOOR_SERVO`, `DHT_SENSOR`, `ULTRASONIC`.
- `state` (JSONB): Trạng thái hiện tại (Ví dụ: `{"on": true}`, `{"speed": 75}`, `{"open": false}`).

---

### 2.5. Bảng `bookings_booking` (Lịch đặt phòng họp)
*Quản lý phiên họp được đăng ký bởi người dùng.*

| Tên trường | Kiểu dữ liệu | Ràng buộc | Ý nghĩa |
| :--- | :--- | :--- | :--- |
| `id` | BigAutoField | Primary Key | Khóa chính |
| `hall_id` | BigInt | Foreign Key (Hall) | Phòng được đăng ký |
| `user_id` | BigInt | Foreign Key (User) | **Người chủ trì cuộc họp** |
| `title` | VarChar(255) | Not Null | Tiêu đề cuộc họp |
| `start_at` | DateTime | Not Null | Thời điểm bắt đầu họp |
| `end_at` | DateTime | Not Null | Thời điểm kết thúc họp |
| `status` | VarChar(20) | Default: 'Chưa Duyệt' | Trạng thái: `Chưa Duyệt`, `Duyệt`, `Từ Chối`, `Đã Hủy` |
| `late_grace_minutes` | Integer | Default: 10 | Số phút ân hạn cho phép tính đi trễ |

---

### 2.6. Bảng `bookings_meetinginvite` & `bookings_attendancerecord` (Lời mời & Điểm danh)

**Bảng `bookings_meetinginvite`**:
- `booking_id` (ForeignKey Booking)
- `user_id` (ForeignKey User): Đồng nghiệp được mời
- `status`: `PENDING` (Chờ phản hồi), `ACCEPTED` (Đã đồng ý), `DECLINED` (Từ chối)
- `invited_at`, `responded_at`: Dấu vết thời gian gửi và phản hồi

**Bảng `bookings_attendancerecord`**:
- `booking_id`, `user_id`: Người tham gia
- `check_in_at`: Thời điểm quét mặt bước vào phòng
- `is_late` (Boolean): Có bị tính là đi trễ hay không
- `late_minutes` (Integer): Số phút trễ so với giờ bắt đầu
- `verified_via` (VarChar): `FACE_AI` / `HOST_MANUAL`

---

### 2.7. Bảng `iot_accessevent` (Nhật ký An ninh Cửa & Cảnh báo Người lạ)
*Lưu vết mọi sự kiện người đứng trước cửa phòng họp.*

- `hall_id`, `booking_id` (Nullable)
- `matched_user_id` (Nullable): Người dùng khớp trong hệ thống (nếu có)
- `result`: `GRANTED` (Mở cửa hợp lệ), `UNKNOWN_FACE` (Người lạ hoàn toàn), `DENIED_NOT_INVITED` (Không có tên trong danh sách mời), `GRANTED_BY_HOST` (Được chủ trì mở từ xa), `REJECTED_BY_HOST` (Bị chủ trì từ chối)
- `snapshot`: Đường dẫn file ảnh chụp từ Camera cửa tại thời điểm quét
- `similarity`: Điểm số Cosine Similarity tính toán được
- `approved_by_id` (Nullable): Người chủ trì đã bấm nút quyết định
