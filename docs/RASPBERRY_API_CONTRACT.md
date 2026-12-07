# TÀI LIỆU GIAO TIẾP API & WEBSOCKET DÀNH CHO MẠCH RASPBERRY PI
## Dự án: SpaceBook Smart Meeting Room IoT

Tài liệu này mô tả đầy đủ giao thức kết nối giữa **Mạch Raspberry Pi** (đặt tại mỗi phòng họp) và **Backend Django SpaceBook IoT**.

---

## 1. Xác thực Mạch Raspberry Pi (Node Authentication)

Mỗi phòng họp gắn với **1 Raspberry Pi Node** duy nhất và có một mã `API Key` riêng (xem tại đầu trang `/iot/halls/<id>/` hoặc trong trang Admin `/django-admin/iot/raspberrynode/`).

- **Khi gọi HTTP REST API**: Đính kèm vào Header:
  ```http
  X-Node-Key: <api_key_cua_phong>
  ```
- **Khi kết nối WebSocket**: Truyền qua query string:
  ```text
  ws://<dia_chi_ip_server>:8000/ws/iot/node/?key=<api_key_cua_phong>
  ```

---

## 2. Danh sách Thiết bị IoT trên mỗi Phòng (Device Codes)

| Mã thiết bị (`code`) | Loại (`type`) | Ý nghĩa | Định dạng `state` |
| :--- | :--- | :--- | :--- |
| `light_1` | `LIGHT` | Đèn 1 - Dãy bàn họp trước | `{"on": true/false}` |
| `light_2` | `LIGHT` | Đèn 2 - Dãy bàn họp giữa | `{"on": true/false}` |
| `light_3` | `LIGHT` | Đèn 3 - Khu vực máy chiếu / Phụ | `{"on": true/false}` |
| `fan_1` | `FAN_DC` | Quạt Động cơ DC (Điều tốc PWM 0–100%) | `{"speed": 0..100}` |
| `door_1` | `DOOR_SERVO` | Khóa cửa Servo thông minh | `{"open": true/false}` |
| `dht_1` | `DHT_SENSOR` | Cảm biến Nhiệt độ & Độ ẩm DHT | `{"temperature": 27.5, "humidity": 65.0}` |
| `us_out`, `us_in` | `ULTRASONIC` | Cặp cảm biến siêu âm Ngoài & Trong cửa | `{"distance_cm": 50.0}` |
| `exit_btn` | `EXIT_BUTTON` | Nút bấm mở cửa phía trong phòng | `{"pressed": false}` |

---

## 3. Các HTTP REST Endpoints (Raspberry gọi lên Backend)

### 3.1. Luồng Quét mặt mở cửa: `POST /api/iot/face/verify/`
- **Khi nào gọi**: Khi cảm biến siêu âm ngoài cửa (`us_out`) phát hiện có người đứng gần (`< 80cm`) $\rightarrow$ Raspberry bật Camera chụp 1 tấm ảnh `.jpg` $\rightarrow$ gửi lên endpoint này.
- **Request (`multipart/form-data`)**:
  - Header: `X-Node-Key: <api_key>`
  - Form file: `image` (File ảnh `.jpg` chụp từ Camera)
- **Response (`200 OK`)**:
  - **Trường hợp 1 – Hợp lệ (`open_door: true`)**:
    ```json
    {
      "result": "GRANTED",
      "open_door": true,
      "door_duration_s": 5,
      "user": {
        "id": 2,
        "username": "nhanvien",
        "fullname": "Trần Thị Mai",
        "is_late": false,
        "late_minutes": 0
      },
      "similarity": 0.684,
      "occupancy": 4,
      "message": "Xin chào Trần Thị Mai! Đã mở cửa phòng."
    }
    ```
    👉 **Hành động trên Raspberry**: Quay Servo `door_1` mở cửa trong `door_duration_s` (5 giây), sau đó đóng lại.
  - **Trường hợp 2 – Người lạ hoặc Chưa bấm Accept (`open_door: false`)**:
    ```json
    {
      "result": "UNKNOWN_FACE",
      "open_door": false,
      "event_id": 15,
      "similarity": 0.21,
      "message": "Cảnh báo: Không nhận diện được khuôn mặt! Đã gửi ảnh cho Người chủ trì xét duyệt."
    }
    ```
    👉 **Hành động trên Raspberry**: Giữ cửa đóng. Nếu Người chủ trì trên Web bấm nút **"Cho phép mở cửa"**, Backend sẽ bắn gói tin WebSocket `command` (`device: "door_1", action: "open"`) xuống để Raspberry mở cửa!

---

### 3.2. Luồng Người đi ra khỏi phòng (Kết hợp Nút bấm C + 2 Siêu âm A): `POST /api/iot/door-exit/`
- **Khi nào gọi**: Khi người trong phòng bấm nút mở cửa (`exit_btn`) hoặc đi qua cặp cảm biến siêu âm theo thứ tự `us_in` $\rightarrow$ `us_out`.
- **Request**:
  - Header: `X-Node-Key: <api_key>`
  - Body: `{"source": "EXIT_BUTTON"}`
- **Response (`200 OK`)**:
  ```json
  {
    "ok": true,
    "hall_id": 1,
    "occupancy": 0,
    "message": "Đã mở cửa ra. Số người còn lại trong phòng: 0."
  }
  ```
  *(Lưu ý: Khi `occupancy` giảm về `0`, Backend sẽ tự động gửi lệnh tắt cả 3 đèn và đưa quạt DC về `0%`!)*

---

### 3.3. Gửi dữ liệu Cảm biến Nhiệt độ & Độ ẩm: `POST /api/iot/telemetry/`
- **Request (`application/json`)**:
  ```json
  {
    "temperature": 29.5,
    "humidity": 68.0,
    "distance_cm": 120.0
  }
  ```

---

### 3.4. Đồng bộ trạng thái khi Raspberry mới khởi động: `GET /api/iot/node/config/`
- Trả về toàn bộ danh sách thiết bị, mã chân GPIO và trạng thái hiện tại (`on`, `speed`) của phòng để Raspberry thiết lập GPIO ban đầu.

---

## 4. Giao thức WebSocket Nhận Lệnh Điều Khiển (`ws/iot/node/?key=<api_key>`)

Raspberry mở kết nối WebSocket duy trì liên tục tới:
`ws://<server_ip>:8000/ws/iot/node/?key=<api_key>`

### 4.1. Các lệnh điều khiển từ Backend gửi xuống Raspberry:
1. **Bật / Tắt Đèn (`light_1`, `light_2`, `light_3`)**:
   ```json
   {
     "type": "command",
     "command_id": 101,
     "device": "light_1",
     "device_type": "LIGHT",
     "action": "set_power",
     "payload": {"on": true}
   }
   ```
2. **Điều chỉnh tốc độ Động cơ DC cho Quạt (`fan_1` PWM 0–100%)**:
   ```json
   {
     "type": "command",
     "command_id": 102,
     "device": "fan_1",
     "device_type": "FAN_DC",
     "action": "set_speed",
     "payload": {"speed": 65}
   }
   ```
3. **Mở khóa cửa Servo (`door_1`)**:
   ```json
   {
     "type": "command",
     "command_id": 103,
     "device": "door_1",
     "device_type": "DOOR_SERVO",
     "action": "open",
     "payload": {"duration_s": 5}
   }
   ```

### 4.2. Gói tin xác nhận (ACK) từ Raspberry gửi lại Backend:
Sau khi điều khiển GPIO thành công, Raspberry gửi lại:
```json
{
  "type": "ack",
  "command_id": 102,
  "ok": true
}
```
