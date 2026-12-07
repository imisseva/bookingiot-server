# SpaceBook IoT - Hệ Thống Quản Lý Phòng Họp Thông Minh, Nhận Diện Khuôn Mặt AI & Điều Khiển Raspberry Pi

Hệ thống **SpaceBook Smart Meeting Room IoT** được xây dựng trên nền tảng **Django 5.2 + Django Channels (WebSocket) + Celery/Redis + Hugging Face Face Embedding (ResNet34 512-d)**.

---

## 1. Tài Liệu Kỹ Thuật Đính Kèm

- 📄 **[Hướng dẫn Cài đặt Hạ tầng & Cấu hình (PostgreSQL, Redis, Celery, .env)](file:///d:/Code%20toi%20chet/Booking_iot/docs/SETUP_INFRA.md)**
- 📄 **[Hợp đồng Giao tiếp API & WebSocket dành cho Mạch Raspberry Pi](file:///d:/Code%20toi%20chet/Booking_iot/docs/RASPBERRY_API_CONTRACT.md)**

---

## 2. Các Tính Năng Cốt Lõi Đã Triển Khai

1. **Phân quyền Hệ thống & Vai trò theo Cuộc họp**:
   - Role hệ thống: `Admin` và `User` (đã lược bỏ bảng Phòng ban để tập trung vào quản lý cuộc họp).
   - Role theo từng cuộc họp: **Người chủ trì (`HOST`)** và **Người tham gia (`PARTICIPANT`)**.
2. **Xác thực Khuôn mặt AI lúc Đăng ký (`Hugging Face ResNet34 512-d`)**:
   - Khi đăng ký tài khoản (`/register/`) hoặc cập nhật Face ID (`/profile/face-enroll/`), người dùng chụp 5 góc mặt qua Webcam (hoặc tải ảnh lên).
   - Backend gửi lên `https://aiwho-embeddingresnet34.hf.space/extract_profile` để trích xuất vector 512 chiều chuẩn hóa L2 và kiểm tra chống trùng khuôn mặt.
3. **Luồng Đặt phòng $\rightarrow$ Đợi Admin Duyệt $\rightarrow$ Chủ trì Thêm người & Gửi Link Accept**:
   - Người dùng đặt lịch họp theo khung giờ cụ thể (`start_at` $\rightarrow$ `end_at`).
   - Khi Admin bấm **`Duyệt`**, hệ thống gửi **Email + WebSocket** thông báo cho Người chủ trì.
   - Từ lúc đó, Người chủ trì mở khóa quyền **Thêm thành viên** vào cuộc họp (`/bookings/<id>/manage/`).
   - Các thành viên được thêm sẽ nhận ngay **WebSocket Popup + Email** chứa link `/bookings/invite/<token>/` để bấm **Đồng ý tham gia (Accept)** hoặc **Từ chối (Decline)**.
4. **Luồng Quét mặt Mở cửa (`Cosine Similarity`) & Báo Người lạ có Ảnh chụp**:
   - Cảm biến siêu âm phát hiện người $\rightarrow$ Camera Raspberry Pi chụp ảnh gửi về `POST /api/iot/face/verify/` $\rightarrow$ Gửi lên Hugging Face `/extract_single` $\rightarrow$ So khớp Cosine tại Backend (`threshold = 0.45`, `margin = 0.05`).
   - Nếu khớp thành viên **đã bấm Accept** (hoặc Chủ trì / Admin) $\rightarrow$ Trả về `open_door: true` để mở khóa cửa Servo, cộng số người trong phòng.
   - Nếu phát hiện **Người lạ (`UNKNOWN_FACE`)** hoặc người chưa Accept $\rightarrow$ Lưu ảnh chụp và đẩy ngay **Cảnh báo kèm ảnh trực tiếp qua WebSocket** tới màn hình của Người chủ trì kèm nút **"Cho phép mở cửa từ xa"**.
5. **Điểm danh Thời gian Vào / Ra & Tô đỏ Người đến trễ**:
   - Tự động lưu giờ vào (`check_in_at`) và giờ ra (`check_out_at`).
   - Nếu vào trễ quá số phút ân hạn (`late_grace_minutes`), hệ thống tự động đánh dấu `is_late = True`, tính số phút trễ và **tô đỏ toàn bộ dòng của người đi trễ** trên giao diện.
6. **Dashboard Điều khiển IoT & Tự động hóa (`Automation Engine`)**:
   - Mỗi phòng gắn 1 Raspberry Pi điều khiển: **3 Đèn chiếu sáng (`light_1`, `light_2`, `light_3`)**, **1 Động cơ DC cho Quạt (`fan_1` PWM 0–100%)**, **1 Khóa cửa Servo (`door_1`)**, **Cảm biến DHT (Nhiệt độ & Độ ẩm)**, **2 Cảm biến siêu âm (Ngoài & Trong)** và **Nút bấm mở cửa trong phòng**.
   - **Tự động hóa**: Tự động điều chỉnh tốc độ quạt DC theo số người và nhiệt độ phòng; khi mọi người đi ra hết (`occupancy == 0`), tự động tắt toàn bộ cả 3 đèn và quạt DC.
7. **Báo cáo & Thống kê (`/reports/`)**:
   - Biểu đồ thống kê tần suất sử dụng phòng, tỷ lệ đúng giờ vs đi trễ, cảnh báo an ninh và xuất báo cáo ra file Excel (`.xlsx`).

---

## 3. Hướng Dẫn Chạy Nhanh & Tài Khoản Thử Nghiệm

```bash
python manage.py seed_data
python manage.py runserver
```
Truy cập trình duyệt tại: **http://127.0.0.1:8000**

| Tài khoản | Mật khẩu | Vai trò | Mô tả thử nghiệm |
| :--- | :--- | :--- | :--- |
| **`admin`** | `admin123` | **Admin** | Duyệt đơn đặt phòng, quản lý toàn bộ phòng họp, thiết bị & Dashboard IoT |
| **`chutri`** | `123456` | **User (Chủ trì)** | Đang chủ trì cuộc họp đã duyệt tại *Phòng họp thông minh Diamond* (thêm người, nhận cảnh báo người lạ, điều khiển IoT) |
| **`nhanvien`** | `123456` | **User (Tham gia)** | Thành viên đã Accept và điểm danh đúng giờ |
| **`thanhvien2`** | `123456` | **User (Đi trễ)** | Thành viên điểm danh trễ 16 phút (hiển thị tô đỏ trên bảng điểm danh) |
| **`thanhvien3`** | `123456` | **User (Chờ Accept)** | Thành viên vừa được mời, đăng nhập vào sẽ thấy lời mời để bấm Accept |
