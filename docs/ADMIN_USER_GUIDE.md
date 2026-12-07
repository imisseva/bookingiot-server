# HƯỚNG DẪN QUẢN TRỊ ADMIN & PHÂN QUYỀN NGƯỜI DÙNG (ADMIN & USER GUIDE)
### Dự án: SpaceBook Smart Meeting Room IoT

Tài liệu này hướng dẫn chi tiết các phân hệ quản trị dành cho **Admin**, trải nghiệm dành cho **Người dùng thường**, và đặc quyền của **Người chủ trì cuộc họp (Host)**.

---

## 1. Phân Hệ Quản Trị Dành Cho Admin (Admin Control Center)

Khi đăng nhập bằng tài khoản có vai trò `role = 'Admin'`, thanh điều hướng sẽ hiển thị menu **"Quản trị Admin"** với **4 nhánh quản lý độc lập**:

```
                              [ QUẢN TRỊ ADMIN ]
                                      |
         +-----------------+----------+----------+-----------------+
         |                 |                     |                 |
  [ 1. PHÒNG HỌP ]  [ 2. LỊCH HỌP ]     [ 3. THIẾT BỊ ]     [ 4. TÀI KHOẢN ]
  • Danh sách phòng • Phê duyệt đơn     +---------------+   • Danh sách User
  • Thêm / Sửa / Xóa• Xem lịch tuần     |               |   • Cấp quyền Admin
  • Cấu hình sức    • Phát hiện trùng   [3A. THƯỜNG]    [3B. IOT] • Kích hoạt Face ID
    chứa & vị trí     lịch tự động      • Máy chiếu     • Đèn relay
                                        • Bảng trắng    • Quạt PWM
                                        • Loa, Micro    • Khóa cửa
```

---

### 1.1. Nhánh 1: Quản Lý Phòng Họp (`/admin/halls/`)
- **Chức năng**: Xem danh sách toàn bộ phòng họp trong tòa nhà/công ty.
- **Thao tác**:
  - Tạo mới phòng họp: Đặt tên phòng, sức chứa (capacity), vị trí tầng làm việc và mô tả tiện ích.
  - Chỉnh sửa trạng thái phòng: Chuyển đổi giữa `Được sử dụng` và `Đang bảo trì` (khi bảo trì, user sẽ không thể đặt phòng này).
  - Tự động liên kết: Khi tạo phòng mới, hệ thống tự động sinh 1 Raspberry Pi Node tương ứng kèm mã `API Key` riêng biệt.

---

### 1.2. Nhánh 2: Quản Lý & Phê Duyệt Lịch Họp (`/admin/bookings/`)
- **Chức năng**: Kiểm soát toàn bộ các đơn đăng ký mượn phòng từ nhân viên.
- **Tính năng thông minh**:
  - **Tự động gắn cờ Xung đột (Conflict Badge)**: Nếu có hai đơn đăng ký trùng khung giờ trên cùng 1 phòng, hệ thống tự động hiển thị nhãn cảnh báo đỏ **"Trùng lịch"** để Admin lưu ý.
  - **Phê duyệt 1 chạm**: Admin bấm **"Duyệt"** (Status $\rightarrow$ `Duyệt`) hoặc **"Từ chối"** (Status $\rightarrow$ `Từ Chối`). Ngay lập tức người đặt sẽ nhận được thông báo thời gian thực qua WebSocket và Email.

---

### 1.3. Nhánh 3: Quản Lý Thiết Bị (Phân Tách 2 Nhánh Rõ Ràng)

Hệ thống phân tách hoàn toàn giữa thiết bị văn phòng truyền thống và thiết bị nhúng IoT:

#### A. Thiết bị Thông thường (`/admin/equipments/`):
- Quản lý các tài sản vật lý: Máy chiếu, màn hình TV, bảng viết, hệ thống loa mic Jabra, bàn ghế hội nghị.
- Admin có thể theo dõi tình trạng hoạt động (`Tốt` / `Bảo trì`) để đội IT bảo dưỡng định kỳ.

#### B. Thiết bị IoT Thông minh (`/admin/iot-devices/`):
- Quản lý các thiết bị kết nối trực tiếp với mạch điều khiển Raspberry Pi:
  - Cụm Đèn chiếu sáng (`light_1`, `light_2`, `light_3`).
  - Quạt Động cơ DC điều tốc (`fan_1`).
  - Chốt khóa cửa điện tử thông minh Servo (`door_1`).
  - Cảm biến môi trường nhiệt ẩm DHT22 (`dht_1`).
- Admin có thể giám sát trạng thái `is_online` của từng Node phần cứng theo thời gian thực.

---

### 1.4. Nhánh 4: Quản Lý Tài Khoản (Accounts) (`/admin/accounts/`)
- **Chức năng**: Quản trị toàn bộ danh sách nhân viên trong hệ thống.
- **Theo dõi Face ID AI**:
  - Cột trạng thái khuôn mặt hiển thị rõ: Người dùng đã nạp Face ID thành công hay chưa (`Đã có Face ID` màu xanh / `Chưa nạp ảnh` màu vàng).
  - Cho phép Admin thay đổi vai trò (chuyển đổi giữa `User` và `Admin`).

---

## 2. Trải Nghiệm Dành Cho Người Dùng Bình Thường (Normal User)

Người dùng thông thường có giao diện trực quan, tinh giản và bảo mật:

1. **Xem danh sách phòng họp**: Tại trang chủ Dashboard, người dùng có thể xem danh sách toàn bộ phòng họp kèm sức chứa, vị trí và trạng thái sẵn sàng.
2. **Click xem chi tiết phòng (`/iot/halls/<id>/`)**:
   - Người dùng xem được đầy đủ mô tả phòng họp, hình ảnh, danh sách thiết bị thường và thiết bị IoT có sẵn trong phòng.
   - **Bảo mật tuyệt đối**: Khối điều khiển IoT (nút bật tắt đèn, thanh trượt quạt, mở khóa cửa) **bị ẩn hoàn toàn**. Người dùng thường không thể can thiệp trái phép vào thiết bị của phòng.
3. **Đặt phòng họp**: Nhập tiêu đề, chọn khung giờ họp, chọn phòng họp mong muốn và gửi đơn chờ duyệt.
4. **Nhận lời mời & Xác nhận**: Khi được đồng nghiệp mời họp, hệ thống tự động bắn thông báo và cho phép người dùng bấm **Chấp nhận (Accept)** hoặc **Từ chối (Decline)**.

---

## 3. Đặc Quyền Dành Cho Người Chủ Trì Cuộc Họp (Meeting Host)

Khi một cuộc họp được Admin phê duyệt, Người đặt phòng trở thành **Người chủ trì (Host)** và sở hữu các đặc quyền cao cấp:

```
+---------------------------------------------------------------------------------------+
|                       ĐẶC QUYỀN CỦA NGƯỜI CHỦ TRÌ (MEETING HOST)                      |
+---------------------------------------------------------------------------------------+
| 1. QUẢN LÝ THÀNH VIÊN VÀ ĐIỂM DANH (/bookings/<id>/manage/):                          |
|    • Thêm / mời đồng nghiệp vào cuộc họp.                                             |
|    • Theo dõi tỷ lệ phản hồi (Accepted / Declined / Pending).                         |
|    • Bảng điểm danh AI tự động cập nhật thời gian thực khi thành viên quét mặt tại cửa|
|    • Tự động đánh dấu dòng đỏ (late-row) đối với các thành viên đi trễ quá số phút    |
|      quy định (late_grace_minutes).                                                   |
+---------------------------------------------------------------------------------------+
| 2. ĐIỀU KHIỂN THIẾT BỊ IOT THEO KHUNG GIỜ HỌP (/iot/halls/<id>/):                     |
|    • Được MỞ KHÓA BẢNG ĐIỀU KHIỂN IOT trước giờ bắt đầu cuộc họp từ 15 đến 30 phút    |
|      và trong suốt thời gian cuộc họp diễn ra.                                        |
|    • Tự do bật/tắt đèn từng khu vực, điều chỉnh tốc độ quạt (0% - 100%) và mở chốt cửa|
|      đón khách.                                                                       |
+---------------------------------------------------------------------------------------+
| 3. PHÊ DUYỆT AN NINH CỬA TỨC THÌ (STRANGER ALERT APPROVAL):                           |
|    • Khi có người lạ hoặc khách chưa đăng ký đứng trước cửa: Trình duyệt Chủ trì lập  |
|      tức hiện hộp thoại cảnh báo khẩn cấp kèm ẢNH CHỤP CAMERA tại cửa.                |
|    • Chủ trì có thể bấm nút "Mở cửa" trực tiếp ngay trên thông báo để cho vào,        |
|      hoặc bấm "Từ chối" để giữ cửa khóa an toàn.                                      |
+---------------------------------------------------------------------------------------+
```
