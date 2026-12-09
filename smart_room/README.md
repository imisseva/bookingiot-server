# Smart Meeting Room — Raspberry Pi + ESP32

Bản triển khai giai đoạn 1, tách hoàn toàn **Web Server** khỏi project Raspberry Pi. Code ESP32 nằm trong **một file `smart_room.ino`**.

## Cấu trúc

```text
smart_room_complete_v2/
├── raspberry/
│   ├── main.py
│   ├── config.py
│   ├── .env                     # Cần sửa URL, token và tài khoản MQTT
│   ├── .env.example
│   ├── requirements.txt
│   ├── vision/
│   │   ├── camera.py            # Camera
│   │   ├── yunet.py             # YuNet phát hiện khuôn mặt
│   │   ├── landmark.py          # Tiền xử lý + D3 (98 điểm + pose)
│   │   ├── alignment.py         # ArcFace 5 điểm 112x112
│   │   ├── pipeline.py          # Pipeline hoàn chỉnh
│   │   └── preview.py           # Buffer + overlay cho cua so OpenCV
│   ├── communication/
│   │   ├── mqtt_client.py       # MQTTfy TLS, lệnh và trạng thái
│   │   ├── esp32_uart.py        # UART hai chiều với ESP32
│   │   ├── image_uploader.py    # HTTPS gửi ảnh sang Web Backend
│   ├── services/
│   │   ├── recognition.py       # Quét khuôn mặt, quyền mở cửa
│   │   ├── device_manager.py    # Lệnh/ACK/cảm biến/đồng bộ MQTT
│   │   └── room_manager.py      # Snapshot trạng thái cục bộ
│   ├── llm/                     # Interface công cụ LLM sau này
│   ├── audio/                   # Dự phòng microphone/STT/TTS
│   ├── models/
│   │   ├── yunet.onnx
│   │   └── d3.onnx
│   ├── tests/
│   └── tools/
├── esp32/smart_room/smart_room.ino
└── docs/WEB_SERVER_CONTRACT.txt
```

## Luồng giao tiếp

**Ảnh:** Camera Pi → YuNet → D3 → Align 112×112 → `HTTPS POST` Web Backend → Hugging Face ResNet34 (Web gọi) → server trả `access.granted` và danh tính trong **HTTP response**. Khi được cấp quyền, Pi gửi UART mở servo. ESP32 xác nhận lượt qua cửa bằng hai IR, chỉ đóng sau khi hai IR thông thoáng 2 giây (hoặc timeout 10 giây nếu không có lượt qua cửa).

**Đèn/quạt:** Web → MQTT/TLS → Raspberry Pi → UART → ESP32 → UART ACK và trạng thái → Raspberry Pi → MQTT → Web. `command/result` trả về cho mọi lệnh, ngay cả khi mức không thay đổi; `devices/state` chỉ gửi khi ESP32 báo mức thay đổi và một lần sau khi kết nối lại MQTT. **Chỉ Web Server được cập nhật Database**, Pi không có database hay thông tin kết nối DB.

**Cảm biến:** ESP32 gửi UART đều đặn mỗi 2,5 giây, Raspberry Pi giữ mẫu mới nhất trong RAM rồi publish MQTT theo `MQTT_SENSOR_INTERVAL_SEC` (mặc định 10 giây). Sự kiện cháy đổi trạng thái được gửi ngay. Hai IR trước/sau cửa hiện xử lý FSM trên ESP32; Pi gửi sự kiện `occupancy/events` sau khi xác nhận chuỗi IR và chờ ACK `occupancy/ack` trước khi xóa hàng đợi retry.

## Cài đặt trên Raspberry Pi OS 64-bit

```bash
cd raspberry
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Sửa **`raspberry/.env`**: nhập `WEB_RECOGNITION_URL`, `WEB_DEVICE_TOKEN`, thông tin MQTTfy (nếu tài khoản yêu cầu) và nguồn camera. Chu kỳ Pi gửi cảm biến về server dùng `MQTT_SENSOR_INTERVAL_SEC=10` (đổi theo nhu cầu, số giây > 0); không có `MQTT_STATE_INTERVAL_SEC` vì đèn/quạt chỉ gửi khi thay đổi hoặc khi MQTT kết nối lại. Các giá trị trong file đang là **placeholder**, không phải mật khẩu hay token thật. Không upload `.env` đã điền lên repository công khai.

Bật UART bằng `sudo raspi-config` (tắt serial login shell, bật serial hardware), kiểm tra thiết bị `/dev/serial0`. Nếu quyền truy cập bị từ chối, thêm người dùng vào nhóm `dialout`, sau đó đăng nhập lại. Nếu dùng camera CSI của Raspberry Pi, cài `sudo apt install python3-picamera2` và chọn `CAMERA_BACKEND=picamera2` trong `.env`.

Chạy thử model trước:

```bash
python tools/check_models.py
python tools/demo_vision.py /path/to/face.jpg aligned_112.jpg
python -m unittest discover -s tests -v
```

Chạy chương trình thực:

```bash
python main.py
```

## Chân ESP32 (giả định ESP32 DevKit WROOM-32)

| Chức năng | GPIO ESP32 | Thiết bị |
|---|---|---|
| UART RX2 | 16 | Raspberry Pi GPIO14 TX, chân vật lý 8 |
| UART TX2 | 17 | Raspberry Pi GPIO15 RX, chân vật lý 10 |
| GND | GND | Raspberry Pi GND, chân vật lý 6 |
| Nhiệt độ | 21 | DHT11 DATA; đổi `DHT22` trong `.ino` nếu sử dụng DHT22 |
| Cảm biến lửa | 22 | Digital DO, mức logic phải phù hợp 3,3 V |
| Servo cửa | 23 | Signal, nguồn servo riêng |
| Quạt driver L9110S | 25, 26 | A-IA (PWM), A-IB (chiều) |
| Đèn LED | 33 | MOSFET driver PWM, không đấu tải trực tiếp vào GPIO |
| Còi tùy chọn | 32 | Mặc định tắt, cần driver phù hợp |
| IR ngoài (IR1), trong (IR2) | 18, 19 | Digital DO, mặc định LOW = bị che |

**ESP32:** Cài board package Arduino-ESP32 core 3.x; cài `ArduinoJson v7`, `DHT sensor library` và `Adafruit Unified Sensor`, mở `esp32/smart_room/smart_room.ino` và Upload. Đảm bảo dùng **nguồn riêng đúng thông số** cho quạt/servo/đèn; nối chung GND tín hiệu. Không nối đầu ra 5V vào GPIO của Pi/ESP32. Nếu module driver là **L9880 thay vì L9110S**, phải kiểm tra lại phần cứng trước khi đấu theo bảng.

Hai IR đã có FSM firmware. Servo ESP32 GPIO23 ở 0° khi khóa, 90° khi mở, PWM 800–1500 µs. Khi Pi dừng, Pi gửi `lock_door`; watchdog ESP32 tự khóa nếu mất heartbeat (chỉ khi hai IR đã nhả). Chi tiết tại `docs/IR_OCCUPANCY_IMPLEMENTATION_VI.md`.

## Phạm vi kiểm thử và giới hạn

- Đã thử **YuNet và D3 ONNX thật**, kiểm tra crop/align 112×112; ảnh tạo ra đã đi qua **ResNet34 ArcFace checkpoint thật** và cho embedding 512 chiều chuẩn hóa.
- 23 bài kiểm thử Python: tiền xử lý, hợp đồng HTTPS bằng mock, MQTT/UART ACK và kiểm tra logic đèn/quạt/cảm biến.
- **Chưa kiểm thử trực tiếp** firmware trên ESP32, camera/UART của Pi, kết nối MQTTfy hoặc Web Backend thật. Môi trường dựng code không có Arduino CLI và chưa có thư viện `paho-mqtt`/`pyserial` trong môi trường kiểm thử offline để chạy gateway trên phần cứng; file `requirements.txt` đã khai báo đầy đủ để cài trên Pi.
- LLM Qwen3-1.7B, microphone/STT/TTS và livestream **WebRTC** là các bước **chưa triển khai**; `vision/preview.py` là cửa sổ OpenCV chạy cục bộ khi dùng `--camera`.
- Mô hình cửa servo chưa có chống kẹt hoặc cảm biến cửa an toàn, chỉ dùng cho mô hình thử nghiệm, không dùng trực tiếp cho cửa thoát hiểm thật. Cảm biến lửa hobby không thay thế hệ thống báo cháy đạt chuẩn.

Khi mất MQTT, các `command/result` và `alerts` được giữ tạm trong **hàng đợi RAM giới hạn 256 bản tin**, gửi lại khi kết nối được phục hồi; nếu Pi mất điện thì hàng đợi này mất. `devices/state` sẽ được đồng bộ lại bằng cách đọc lại trạng thái ESP32. Riêng sự kiện occupancy được lưu trong SQLite cục bộ trên Pi chỉ để retry tới khi backend ACK `recorded`; đây không phải DB nghiệp vụ của server.

Đặc tả JSON và MQTT Topic cần Web Server thực hiện nằm tại **`docs/WEB_SERVER_CONTRACT.txt`**.

## Xem camera CLI để chỉnh nhận diện

```bash
cd raspberry
python main.py --camera       # mở cửa sổ OpenCV trên desktop Raspberry Pi
# Nhấn q hoặc Esc để thoát, python main.py để chạy không mở cửa sổ
```

Bản ZIP cập nhật không đóng gói file `.env` có thể chứa token/mật khẩu: hãy giữ `.env` cũ trên Pi hoặc sao chép `.env.example` rồi cấu hình.

**Debug camera độc lập không cần MQTT / Web Backend:**

```bash
cd raspberry
python tools/camera_debug.py --min-blur 20 --max-yaw 50
```
