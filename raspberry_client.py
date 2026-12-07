#!/usr/bin/env python3
"""
SpaceBook Smart Meeting Room IoT - Raspberry Pi Client
======================================================
Kịch bản chạy trực tiếp trên mạch Raspberry Pi 4 / 3B+ đặt tại phòng họp.

Các chức năng:
1. Kết nối WebSocket 2 chiều với Backend để nhận lệnh điều khiển (Đèn relay, Quạt DC PWM, Servo chốt cửa).
2. Định kỳ đọc cảm biến DHT22 (Nhiệt độ, Độ ẩm) gửi lên Backend.
3. Cảm biến siêu âm ngoài cửa phát hiện người (<80cm) -> Camera chụp ảnh gửi lên Backend xác thực khuôn mặt (Face ID).
4. Nhận phản hồi mở cửa hợp lệ (hoặc Chủ trì duyệt mở từ xa) -> Kích hoạt Servo mở cửa trong 5 giây.
5. Nút bấm Exit phía trong phòng -> Gửi tín hiệu người đi ra ngoài để hệ thống đếm sĩ số và tự tắt thiết bị khi hết người.

Hỗ trợ 2 chế độ:
- Chế độ Phần cứng thật: Chạy trên Raspberry Pi OS với RPi.GPIO, cv2, Adafruit_DHT.
- Chế độ Giả lập (Mock Mode): Tự động kích hoạt nếu chạy trên máy tính cá nhân hoặc chưa cắm linh kiện.
"""

import os
import sys
import time
import json
import threading
import requests
import websocket

# ==============================================================================
# 1. CẤU HÌNH KẾT NỐI SERVER BACKEND & PHÒNG HỌP
# ==============================================================================
SERVER_HOST = os.getenv("SPACEBOOK_SERVER", "127.0.0.1").strip()  # Ví dụ: 192.168.1.50 hoặc your-app.up.railway.app
SERVER_PORT = os.getenv("SPACEBOOK_PORT", "").strip()             # Để trống khi dùng domain cloud (443), local thì đặt 8001
USE_SSL = os.getenv("SPACEBOOK_USE_SSL", "").lower() in ("true", "1", "yes")
API_KEY = os.getenv("SPACEBOOK_NODE_KEY", "rasp_sample_node_key_phong_1")  # Lấy trong trang Admin hoặc Chi tiết phòng

# Tự nhận diện HTTPS/WSS nếu người dùng truyền https:// vào SPACEBOOK_SERVER hoặc bật SPACEBOOK_USE_SSL
if SERVER_HOST.startswith("https://"):
    USE_SSL = True
    SERVER_HOST = SERVER_HOST.removeprefix("https://").rstrip("/")
elif SERVER_HOST.startswith("http://"):
    USE_SSL = False
    SERVER_HOST = SERVER_HOST.removeprefix("http://").rstrip("/")

if not SERVER_PORT and not USE_SSL:
    SERVER_PORT = "8001"

_http_scheme = "https" if USE_SSL else "http"
_ws_scheme = "wss" if USE_SSL else "ws"
_port_suffix = f":{SERVER_PORT}" if SERVER_PORT and not (USE_SSL and SERVER_PORT == "443") else ""

HTTP_BASE_URL = f"{_http_scheme}://{SERVER_HOST}{_port_suffix}"
WS_BASE_URL = f"{_ws_scheme}://{SERVER_HOST}{_port_suffix}/ws/iot/node/?key={API_KEY}"

HEADERS = {
    "X-Node-Key": API_KEY,
    "Accept": "application/json"
}

# ==============================================================================
# 2. CẤU HÌNH CHÂN GPIO PHẦN CỨNG (BCM PINOUT)
# ==============================================================================
PIN_LIGHT_1 = 17     # Relay Đèn 1
PIN_LIGHT_2 = 27     # Relay Đèn 2
PIN_LIGHT_3 = 22     # Relay Đèn 3
PIN_FAN_PWM = 18     # Quạt DC điều tốc PWM
PIN_SERVO_DOOR = 12  # Chốt khóa cửa Servo SG90 / MG996R
PIN_DHT22 = 4        # Cảm biến Nhiệt độ / Độ ẩm DHT22
PIN_US_TRIG = 5      # Cảm biến siêu âm Ngoài cửa (TRIG)
PIN_US_ECHO = 6      # Cảm biến siêu âm Ngoài cửa (ECHO)
PIN_EXIT_BTN = 26    # Nút bấm mở cửa phía trong phòng

# Kiểm tra thư viện phần cứng
IS_RASPBERRY_HARDWARE = False
try:
    import RPi.GPIO as GPIO
    import cv2
    IS_RASPBERRY_HARDWARE = True
except ImportError:
    IS_RASPBERRY_HARDWARE = False

fan_pwm_instance = None
servo_pwm_instance = None


def setup_gpio():
    """Khởi tạo cấu hình chân GPIO trên Raspberry Pi."""
    global fan_pwm_instance, servo_pwm_instance
    if not IS_RASPBERRY_HARDWARE:
        print("[Hardware] Không tìm thấy thư viện RPi.GPIO -> Chạy ở chế độ MÔ PHỎNG (MOCK MODE).")
        return

    GPIO.setmode(GPIO.BCM)
    GPIO.setwarnings(False)

    # Đèn Relay (Active LOW hoặc HIGH tùy module relay)
    GPIO.setup(PIN_LIGHT_1, GPIO.OUT, initial=GPIO.LOW)
    GPIO.setup(PIN_LIGHT_2, GPIO.OUT, initial=GPIO.LOW)
    GPIO.setup(PIN_LIGHT_3, GPIO.OUT, initial=GPIO.LOW)

    # Quạt DC (PWM tần số 1000Hz)
    GPIO.setup(PIN_FAN_PWM, GPIO.OUT)
    fan_pwm_instance = GPIO.PWM(PIN_FAN_PWM, 1000)
    fan_pwm_instance.start(0)

    # Servo Cửa (PWM tần số 50Hz chu kỳ 20ms)
    GPIO.setup(PIN_SERVO_DOOR, GPIO.OUT)
    servo_pwm_instance = GPIO.PWM(PIN_SERVO_DOOR, 50)
    servo_pwm_instance.start(7.5)  # Góc 0 độ (Khóa cửa)

    # Cảm biến siêu âm
    GPIO.setup(PIN_US_TRIG, GPIO.OUT, initial=GPIO.LOW)
    GPIO.setup(PIN_US_ECHO, GPIO.IN)

    # Nút bấm Exit trong phòng
    GPIO.setup(PIN_EXIT_BTN, GPIO.IN, pull_up_down=GPIO.PUD_UP)
    print("[Hardware] Đã khởi tạo cấu hình chân GPIO phần cứng thành công!")


# ==============================================================================
# 3. ĐIỀU KHIỂN THIẾT BỊ NGOẠI VI (ACTUATORS)
# ==============================================================================
def set_light(pin, turn_on):
    state_str = "BẬT" if turn_on else "TẮT"
    print(f"[Thiết bị] Đèn (Chân GPIO {pin}): {state_str}")
    if IS_RASPBERRY_HARDWARE:
        GPIO.output(pin, GPIO.HIGH if turn_on else GPIO.LOW)


def set_fan_speed(speed_percent):
    speed = max(0, min(100, int(speed_percent)))
    print(f"[Thiết bị] Quạt DC (PWM Chân {PIN_FAN_PWM}): Tốc độ {speed}%")
    if IS_RASPBERRY_HARDWARE and fan_pwm_instance:
        fan_pwm_instance.ChangeDutyCycle(speed)


def open_door_servo(duration_s=5):
    print(f"[Khóa Cửa] >> MỞ CHỐT SERVO (Quay 90 độ) trong {duration_s} giây...")
    if IS_RASPBERRY_HARDWARE and servo_pwm_instance:
        servo_pwm_instance.ChangeDutyCycle(12.5)  # Xung 2.5ms = Góc 90 độ mở cửa

    time.sleep(duration_s)

    print("[Khóa Cửa] >> ĐÓNG CHỐT CỬA LẠI AN TOÀN (Góc 0 độ).")
    if IS_RASPBERRY_HARDWARE and servo_pwm_instance:
        servo_pwm_instance.ChangeDutyCycle(7.5)   # Xung 1.5ms = Góc 0 độ khóa


# ==============================================================================
# 4. WEBSOCKET CLIENT: NHẬN LỆNH TỪ BACKEND ĐIỀU KHIỂN PHẦN CỨNG
# ==============================================================================
def on_ws_message(ws, message):
    try:
        data = json.loads(message)
        msg_type = data.get("type")

        if msg_type == "NODE_CONNECTED":
            print(f"[WebSocket Server] {data.get('message')} - Phòng: {data.get('hall_name')}")

        elif msg_type == "command":
            cmd_id = data.get("command_id")
            device = data.get("device")
            action = data.get("action")
            payload = data.get("payload", {})

            print(f"\n[LỆNH NHẬN ĐƯỢC #{cmd_id}] Thiết bị: {device} | Hành động: {action} | Payload: {payload}")

            # 1. Điều khiển Đèn
            if device == "light_1":
                set_light(PIN_LIGHT_1, payload.get("on", False))
            elif device == "light_2":
                set_light(PIN_LIGHT_2, payload.get("on", False))
            elif device == "light_3":
                set_light(PIN_LIGHT_3, payload.get("on", False))

            # 2. Điều khiển Quạt
            elif device == "fan_1" or action == "set_speed":
                set_fan_speed(payload.get("speed", 0))

            # 3. Điều khiển Mở cửa
            elif device == "door_1" or action == "open":
                dur = payload.get("duration", payload.get("duration_s", 5))
                threading.Thread(target=open_door_servo, args=(dur,), daemon=True).start()

            # Bắn xác nhận ACK lên Server
            if cmd_id:
                ack_packet = json.dumps({
                    "type": "ack",
                    "command_id": cmd_id,
                    "status": "ACKED"
                })
                ws.send(ack_packet)
                print(f"[ACK] Đã phản hồi thành công lệnh #{cmd_id} lên Server.")

    except Exception as e:
        print(f"[WebSocket Error] Lỗi xử lý message: {e}")


def on_ws_error(ws, error):
    print(f"[WebSocket Error] {error}")


def on_ws_close(ws, close_status_code, close_msg):
    print(f"[WebSocket] Đã ngắt kết nối (Code {close_status_code}). Tự động kết nối lại sau 3s...")
    time.sleep(3)


def on_ws_open(ws):
    print(f"[WebSocket] Đã kết nối thành công tới Backend Server: {WS_BASE_URL}")


def start_websocket_loop():
    """Vòng lặp giữ kết nối WebSocket liên tục."""
    while True:
        try:
            ws = websocket.WebSocketApp(
                WS_BASE_URL,
                on_open=on_ws_open,
                on_message=on_ws_message,
                on_error=on_ws_error,
                on_close=on_ws_close
            )
            ws.run_forever(ping_interval=25, ping_timeout=10)
        except Exception as e:
            print(f"[WebSocket Loop] Mất kết nối: {e}. Thử lại sau 5s...")
            time.sleep(5)


# ==============================================================================
# 5. REST API UPLINK: GỬI CẢM BIẾN DHT22 ĐỊNH KỲ (MỖI 15 GIÂY)
# ==============================================================================
def read_dht22_sensor():
    """Đọc nhiệt độ & độ ẩm từ cảm biến DHT22."""
    if IS_RASPBERRY_HARDWARE:
        try:
            import Adafruit_DHT
            hum, temp = Adafruit_DHT.read_retry(Adafruit_DHT.DHT22, PIN_DHT22)
            if hum is not None and temp is not None:
                return round(temp, 1), round(hum, 1)
        except Exception:
            pass
    # Giá trị mô phỏng nếu không có cảm biến
    import random
    return round(random.uniform(26.5, 29.5), 1), round(random.uniform(60.0, 70.0), 1)


def telemetry_thread_worker():
    """Tiến trình ngầm gửi thông số môi trường lên Server."""
    print("[Telemetry] Bắt đầu luồng gửi cảm biến DHT22 định kỳ mỗi 15 giây...")
    while True:
        temp, hum = read_dht22_sensor()
        try:
            url = f"{HTTP_BASE_URL}/api/iot/telemetry/"
            resp = requests.post(url, json={"temperature": temp, "humidity": hum}, headers=HEADERS, timeout=5)
            if resp.status_code == 200:
                print(f"[Telemetry DHT22] Đã gửi -> Nhiệt độ: {temp}°C | Độ ẩm: {hum}% (HTTP 200)")
            else:
                print(f"[Telemetry Warning] Gửi cảm biến thất bại: HTTP {resp.status_code}")
        except Exception as e:
            print(f"[Telemetry Error] Không thể kết nối tới Server: {e}")

        time.sleep(15)


# ==============================================================================
# 6. CAMERA QUÉT KHUÔN MẶT KHI CÓ NGƯỜI ĐỨNG TRƯỚC CỬA
# ==============================================================================
def capture_face_image():
    """Chụp 1 tấm ảnh từ Camera USB / Raspberry Pi Camera."""
    photo_path = "/tmp/door_scan.jpg" if os.name != "nt" else "door_scan.jpg"
    if IS_RASPBERRY_HARDWARE:
        try:
            cam = cv2.VideoCapture(0)
            ret, frame = cam.read()
            if ret:
                cv2.imwrite(photo_path, frame)
            cam.release()
            return photo_path
        except Exception as e:
            print(f"[Camera Error] Lỗi chụp ảnh: {e}")

    # Tạo file ảnh giả lập nếu không có camera thật
    with open(photo_path, "wb") as f:
        f.write(b"MOCK_FACE_IMAGE_DATA")
    return photo_path


def trigger_face_verification():
    """Chụp ảnh và gửi lên Backend để xác thực khuôn mặt AI."""
    print("\n[AI Face ID] >> Đang chụp ảnh khuôn mặt người đứng trước cửa...")
    photo_path = capture_face_image()

    try:
        url = f"{HTTP_BASE_URL}/api/iot/face/verify/"
        with open(photo_path, "rb") as img_file:
            files = {"image": ("door_scan.jpg", img_file, "image/jpeg")}
            resp = requests.post(url, files=files, headers=HEADERS, timeout=12)

        data = resp.json()
        result = data.get("result")
        open_door = data.get("open_door", False)
        msg = data.get("message", "")

        print(f"[AI Face ID Result] Kết quả: [{result}] - Mở cửa: {open_door}")
        print(f"[AI Face ID Msg] {msg}")

        if open_door:
            dur = data.get("door_duration_s", 5)
            threading.Thread(target=open_door_servo, args=(dur,), daemon=True).start()
        else:
            print("[An Ninh] Cửa giữ khóa. Nếu là người lạ/chưa mời, hệ thống đã thông báo cho Chủ trì.")

    except Exception as e:
        print(f"[AI Face ID Error] Lỗi gửi ảnh xác thực: {e}")


def notify_door_exit():
    """Báo hiệu có người bước ra khỏi phòng họp."""
    print("\n[Cửa Ra] >> Nút Exit được bấm / Cảm biến phát hiện 1 người đi ra ngoài...")
    try:
        url = f"{HTTP_BASE_URL}/api/iot/door-exit/"
        resp = requests.post(url, json={"source": "EXIT_BUTTON"}, headers=HEADERS, timeout=5)
        print(f"[Cửa Ra Response] Sĩ số phòng hiện tại: {resp.json().get('occupancy', 0)} người.")
    except Exception as e:
        print(f"[Cửa Ra Error] {e}")


# ==============================================================================
# 7. HÀM CHÍNH (MAIN ENTRYPOINT)
# ==============================================================================
def main():
    print("=" * 65)
    print(" SPACEBOOK SMART MEETING ROOM - RASPBERRY PI IOT CLIENT")
    print(f" Kết nối Server: {HTTP_BASE_URL}")
    print(f" API Key Node:   {API_KEY}")
    print(f" Chế độ chạy:    {'PHẦN CỨNG THẬT (RPi.GPIO + Camera)' if IS_RASPBERRY_HARDWARE else 'GIẢ LẬP (MOCK MODE)'}")
    print("=" * 65)

    setup_gpio()

    # 1. Khởi chạy luồng WebSocket nhận lệnh ngầm
    ws_thread = threading.Thread(target=start_websocket_loop, daemon=True)
    ws_thread.start()

    # 2. Khởi chạy luồng gửi cảm biến DHT22 định kỳ
    dht_thread = threading.Thread(target=telemetry_thread_worker, daemon=True)
    dht_thread.start()

    print("\n[Hệ thống Sẵn sàng] Mạch Raspberry Pi đang hoạt động!")
    print("Phím tắt thử nghiệm nhanh qua bàn phím:")
    print("  - Bấm phím [1] + Enter: Giả lập Quét khuôn mặt trước cửa (Face ID)")
    print("  - Bấm phím [2] + Enter: Giả lập 1 người bấm nút Exit đi ra ngoài")
    print("  - Bấm [Ctrl + C]: Thoát chương trình\n")

    try:
        while True:
            cmd = input().strip()
            if cmd == "1":
                trigger_face_verification()
            elif cmd == "2":
                notify_door_exit()
    except KeyboardInterrupt:
        print("\n[Dừng mạch] Đang thoát chương trình...")
        if IS_RASPBERRY_HARDWARE:
            GPIO.cleanup()
        sys.exit(0)


if __name__ == "__main__":
    main()
