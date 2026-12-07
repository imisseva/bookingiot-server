# LUỒNG HOẠT ĐỘNG TỪNG CHỨC NĂNG CỐT LÕI (CORE FEATURE FLOWS)
### Dự án: SpaceBook Smart Meeting Room IoT

Tài liệu này mô tả chi tiết từng bước (Step-by-step) của các luồng nghiệp vụ quan trọng nhất trong hệ thống, kèm theo các điều kiện logic kiểm tra và sơ đồ tuần tự (Sequence Diagram).

---

## 1. Luồng Đăng Ký Tài Khoản & Khuôn Mặt AI (Face Enrollment)

Thay vì yêu cầu người dùng mở webcam chụp trực tiếp (dễ lỗi trình duyệt trên môi trường web và mạng nội bộ), hệ thống cho phép người dùng **tải ảnh chân dung rõ mặt lên**.

```mermaid
sequenceDiagram
    autonumber
    actor User as Người dùng
    participant UI as Giao diện Web
    participant View as accounts.views (Register / Enroll)
    participant HF as AI ResNet34 Service
    participant DB as Database

    User->>UI: Điền thông tin + Tải ảnh khuôn mặt (JPG/PNG)
    UI->>View: POST /auth/register/ hoặc /auth/face-enroll/
    View->>View: Kiểm tra định dạng ảnh (kích thước < 5MB)
    View->>HF: Gọi POST https://aiwho-embeddingresnet34.hf.space/extract_profile
    alt Không tìm thấy khuôn mặt trong ảnh
        HF-->>View: Trả về lỗi: "Không phát hiện khuôn mặt nào"
        View-->>UI: Báo lỗi "Vui lòng chọn ảnh chụp thẳng, rõ nét"
    else Trích xuất thành công
        HF-->>View: Trả về mảng 512 số thực (Embedding Vector)
        View->>DB: Lưu user.face_embedding = vector & user.face_enrolled = True
        View-->>UI: Thông báo thành công và chuyển hướng đến Dashboard
    end
```

---

## 2. Luồng Đặt Phòng Họp & Phê Duyệt Lịch Họp (Booking & Approval Flow)

```mermaid
sequenceDiagram
    autonumber
    actor Host as Người đặt phòng
    participant Sys as Hệ thống SpaceBook
    actor Admin as Quản trị viên (Admin)

    Host->>Sys: Chọn phòng, nhập Tiêu đề, Thời gian bắt đầu & kết thúc
    Sys->>Sys: Kiểm tra Xung đột lịch (Booking Conflict Check)
    alt Bị trùng lịch với cuộc họp đã duyệt khác
        Sys-->>Host: Báo lỗi: "Khung giờ này phòng đã có cuộc họp khác đã được duyệt!"
    else Không xung đột
        Sys->>Sys: Tạo Booking mới với trạng thái: "Chưa Duyệt"
        Sys-->>Admin: Bắn thông báo thời gian thực qua WebSocket (NEW_BOOKING)
        Admin->>Sys: Vào trang duyệt lịch (/admin/bookings/)
        alt Admin bấm "Duyệt"
            Sys->>Sys: Cập nhật booking.status = 'Duyệt'
            Sys-->>Host: Gửi Email + Bắn WebSocket thông báo (kèm link Quản lý họp)
        else Admin bấm "Từ chối"
            Sys->>Sys: Cập nhật booking.status = 'Từ Chối'
            Sys-->>Host: Gửi Email + Bắn WebSocket thông báo lý do
        end
    end
```

---

## 3. Luồng Mời Thành Viên & Điểm Danh AI Kèm Phát Hiện Đi Trễ

Cuộc họp sau khi được phê duyệt sẽ cho phép Người chủ trì mời các đồng nghiệp tham gia:

1. **Người chủ trì gửi lời mời**: Chủ trì nhập tên đồng nghiệp tại trang quản lý cuộc họp (`/bookings/<id>/manage/`). Hệ thống tạo bản ghi `MeetingInvite` với trạng thái `PENDING` và bắn Toast thông báo tức thì tới người được mời qua WebSocket.
2. **Người được mời xác nhận**: Người nhận click vào liên kết xem thông tin cuộc họp và chọn:
   - **Chấp nhận (ACCEPTED)**: Được cấp quyền quét mặt mở cửa khi đến giờ họp.
   - **Từ chối (DECLINED)**: Hệ thống ghi nhận lý do vắng mặt.
3. **Quét mặt điểm danh tại cửa**:
   - Khi thành viên bước đến cửa, camera cửa chụp ảnh và gửi lên `/api/iot/face/verify/`.
   - Hệ thống so khớp Face ID và xác định danh tính $U$.
   - **Thuật toán tính toán Đi trễ**:
     - Lấy mốc thời gian bắt đầu họp: $T_{start}$.
     - Lấy thời gian ân hạn cho phép: $T_{grace}$ (`late_grace_minutes`, mặc định 10 phút).
     - Thời gian người dùng quét mặt: $T_{scan}$.
     - **Nếu $T_{scan} > T_{start} + T_{grace}$**:
       $$\text{late\_minutes} = \left\lfloor \frac{T_{scan} - T_{start}}{60} \right\rfloor$$
       Đánh dấu bản ghi `AttendanceRecord`: `is_late = True`, `late_minutes = late_minutes`.
       Hệ thống highlight dòng màu đỏ cảnh báo (`late-row`) trên bảng danh sách điểm danh!
     - **Nếu $T_{scan} \le T_{start} + T_{grace}$**:
       Đánh dấu `is_late = False`, điểm danh đúng giờ (nhãn Xanh).

---

## 4. Luồng Nhận Diện Khuôn Mặt Tại Cửa & Cảnh Báo Người Lạ (Stranger Alert)

Đây là tính năng an ninh cốt lõi giúp bảo vệ phòng họp thông minh:

```mermaid
sequenceDiagram
    autonumber
    actor Person as Người đứng trước cửa
    participant Cam as Camera + Raspberry Pi
    participant API as Backend SpaceBook
    actor Host as Người chủ trì cuộc họp (Đang mở Web)

    Person->>Cam: Đứng trước cửa (< 80cm)
    Cam->>API: POST /api/iot/face/verify/ (Gửi ảnh chụp camera)
    API->>API: So khớp Cosine Similarity với Database
    alt Không khớp bất kỳ User nào trong Database (< 0.45)
        API->>API: Đánh dấu: UNKNOWN_FACE (Người lạ hoàn toàn)
        API->>API: Lưu ảnh snapshot vào AccessEvent
        API-->>Host: Bắn WebSocket STRANGER_ALERT kèm ẢNH CHỤP CAMERA & 2 nút bấm
        Note over Host: Popup đỏ cảnh báo xuất hiện trên màn hình Chủ trì
        alt Chủ trì bấm "Mở cửa" (Approve)
            Host->>API: POST /access/events/<id>/approve/
            API->>Cam: Gửi lệnh WebSocket {action: "OPEN", duration: 5}
            Cam-->>Person: Chốt cửa mở trong 5 giây để bước vào
        else Chủ trì bấm "Từ chối" (Reject)
            Host->>API: POST /access/events/<id>/reject/
            API-->>Person: Cửa giữ nguyên trạng thái khóa an toàn
        end
    else Khớp User nhưng User KHÔNG CÓ TRONG DANH SÁCH MỜI
        API->>API: Đánh dấu: DENIED_NOT_INVITED
        API-->>Host: Bắn WebSocket cảnh báo: "Đồng nghiệp X chưa được mời vào họp"
        Note over Host: Chủ trì có thể bấm Mở cửa nếu đồng ý cho dự thính
    else Khớp User và ĐƯỢC MỜI VÀO CUỘC HỌP
        API->>API: Đánh dấu: GRANTED
        API->>Cam: Trả về open_door: true (Mở cửa 5 giây)
        API->>API: Tự động ghi nhận điểm danh vào AttendanceRecord
    end
```

---

## 5. Luồng Tự Động Hóa Năng Lượng Theo Sĩ Số (Energy Saving Automation)

Hệ thống theo dõi sĩ số thực tế trong phòng họp thông qua biến `hall.current_occupancy`:

1. **Khi có người vào phòng**:
   - Khi quét mặt hợp lệ hoặc Chủ trì duyệt mở cửa: `current_occupancy = current_occupancy + 1`.
   - Nếu trước đó phòng đang trống (`current_occupancy == 0`), hệ thống **tự động kích hoạt Đèn chiếu sáng và Quạt làm mát** để chào đón người vào họp.
2. **Khi có người ra ngoài phòng**:
   - Người trong phòng bấm nút mở cửa bên trong (`exit_btn`) hoặc đi qua cảm biến siêu âm cửa ra (`us_in` $\rightarrow$ `us_out`).
   - Raspberry Pi gửi tín hiệu `POST /api/iot/door-exit/`.
   - Hệ thống giảm sĩ số: `current_occupancy = max(0, current_occupancy - 1)`.
3. **Tự động ngắt điện khi hết người (Auto Power-Off)**:
   - Khi người cuối cùng rời phòng và `current_occupancy == 0`:
   - Hệ thống tự động phát lệnh tắt toàn bộ đèn (`light_1`, `light_2`, `light_3` $\rightarrow$ `OFF`) và tắt quạt (`fan_1` $\rightarrow$ `speed: 0`).
   - Tiết kiệm 100% điện năng lãng phí khi cuộc họp kết thúc mà người tham gia quên tắt thiết bị.

---

## 6. Luồng Phân Quyền Điều Khiển Thiết Bị Của Người Chủ Trì (Host Control Window)

Nhằm đảm bảo an toàn thiết bị và bảo mật phòng họp:

- **Người dùng bình thường (Normal User)**:
  - Khi click vào bất kỳ phòng họp nào, hệ thống **chỉ hiển thị thông tin mô tả, danh sách thiết bị thường và thiết bị IoT ở chế độ xem tĩnh (Read-only)**.
  - Khối điều khiển IoT bị ẩn hoàn toàn để tránh người không có thẩm quyền can thiệp.
- **Người chủ trì cuộc họp (Meeting Host)**:
  - Khối điều khiển IoT chỉ được **mở khóa (Unlock)** khi thỏa mãn điều kiện thời gian:
    $$\text{Thời gian hiện tại} \in \big[ T_{start} - 30\text{ phút}, \; T_{end} \big]$$
  - Cho phép người chủ trì vào phòng **sớm hơn từ 15 đến 30 phút** để bật điều hòa, mở đèn, chuẩn bị máy chiếu phục vụ cuộc họp.
  - Nếu truy cập ngoài khung giờ này: Giao diện hiển thị banner cảnh báo màu vàng thông báo thời điểm sẽ mở khóa điều khiển.
