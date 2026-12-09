# Raspberry Pi → SpaceBook: API và kiểu dữ liệu

`BASE_URL` là HTTP(S) URL của Django API, ví dụ `http://192.168.1.10:8001` khi chạy Docker split services. `NODE_API_KEY` là `RaspberryNode.api_key`. Dùng HTTPS khi qua Internet.

```python
import os
import requests

BASE_URL = os.environ["SPACEBOOK_API_URL"].rstrip("/")
NODE_API_KEY = os.environ["SPACEBOOK_NODE_KEY"]
AUTH = {"Authorization": f"Bearer {NODE_API_KEY}", "Accept": "application/json"}
```

Agent API chỉ nhận Bearer token. IoT HTTP nhận Bearer hoặc `X-Node-Key`; dùng Bearer cho thống nhất. `room_id` là string như `"room-01"`; `hall_id` là integer trong DB. Agent tự lấy phòng từ token, nên **không gửi** hai trường đó trong Agent request. JSON dùng UTF-8, boolean là `true`/`false`, thời gian là ISO 8601 UTC.

## 1. Agent: Pi gửi text, nhận text

| Method, path | Content-Type | Đầu vào | Đầu ra |
|---|---|---|---|
| `POST /api/agent/device/chat/` | `application/json` | `text`: string 1–1500 ký tự | JSON chứa câu trả lời text |

Wake word, ghi âm, STT và TTS chạy trên Pi. Pi chỉ gửi transcript dạng text lên server. Server chạy LangGraph trong phòng gắn với token rồi trả `reply_text`; Pi dùng text đó để TTS và phát loa. Endpoint audio cũ `/api/agent/device/voice/` không còn được cung cấp. Các endpoint STT/TTS của mobile giữ nguyên.

```python
transcript = "Tắt đèn"  # Kết quả STT chạy trên Pi
if not transcript.strip():
    # Pi tự nói: "Tôi không nghe rõ, cậu có thể nói lại được không?"
    raise ValueError("STT không nhận được nội dung")
response = requests.post(
    f"{BASE_URL}/api/agent/device/chat/",
    headers=AUTH,
    json={"text": transcript},
    timeout=120,
)
response.raise_for_status()
result = response.json()
reply_text: str = result["reply_text"]
# Pi đưa reply_text vào TTS cục bộ và phát ra loa.
```

Phản hồi mẫu (rút gọn):

```json
{
  "success": true,
  "request_id": "agent_123456789abc",
  "room_id": "room-01",
  "transcript": "Tắt đèn",
  "action": "light_control",
  "reply_text": "Đã gửi lệnh đặt đèn tại Phòng 1 thành 0%.",
  "data": {"ok": true, "code": "executed", "device": "light", "level": 0, "command_id": "cmd_1234567890"}
}
```

Phản hồi chỉ là JSON text, không có MP3 hoặc `audio_base64`. `transcript` là text Pi đã gửi. Pi tự xử lý trường hợp STT không nghe rõ, không gửi chuỗi rỗng lên server. HTTP `401` trả `error="invalid_device_token"`; `400` trả `error="expected_json"`, `"text_must_be_1_to_1500_chars"` hoặc `"device_context_is_token_bound"`; lỗi Agent trả `503`/`504` cùng `reply_text` để Pi có thể phát lời báo lỗi.

Endpoint chat chỉ trả text, không trả MP3. Không gửi `hall_id`, `room_id`, `confirm_action`: server trả `400 device_context_is_token_bound`. Lệnh đèn/quạt chỉ tác động đến phòng gắn với token. `data.code="executed"` nghĩa là đã **gửi** lệnh MQTT; chỉ coi là phần cứng đã áp dụng khi nhận `command/result` với `status="applied"`. Mở cửa bằng giọng nói hiện bị chặn.

Lệnh đèn/quạt từ giọng nói được giữ ưu tiên trước automation trong `IOT_VOICE_OVERRIDE_MINUTES` phút (mặc định 10) khi phòng có người. Khi `occupancy=0`, server bắt đầu đếm thời gian phòng trống và chỉ tắt đèn/quạt sau `IOT_EMPTY_ROOM_TIMEOUT_MINUTES` phút (mặc định 5), kể cả khi người cuối cùng vừa rời phòng. Việc tắt được kiểm tra ở lần xử lý telemetry hoặc sự kiện IoT tiếp theo sau khi hết hạn; Pi cần tiếp tục gửi cảm biến định kỳ.

## 2. IoT HTTP: Pi gửi server

| Method, path | Content-Type | Đầu vào | Đầu ra chính |
|---|---|---|---|
| `GET /api/iot/node/config/` | không có body | Bearer token | `node`, `automation`, `devices` |
| `POST /api/v1/recognitions` | `multipart/form-data` | `image`: JPEG bắt buộc; `request_id`: string duy nhất; `room_id`: string | `recognized`: bool, `person`: object/null, `access.granted`: bool, `access.reason`: string |
| `POST /api/iot/face/verify/` | như trên | Alias của recognition | như trên |
| `POST /api/iot/telemetry/` | `application/json` | `temperature_c` hoặc `temperature`: number; `humidity`: number; `fire_detected`: bool | `ok`: bool, trạng thái cảm biến |
| `POST /api/iot/door-exit/` | `application/x-www-form-urlencoded` | `source`: string tùy chọn | `ok`: bool, `hall_id`: int, `occupancy`: int, `is_anomaly`: bool |

`/api/v1/recognitions/` có dấu `/` cuối cũng hợp lệ. `request_id` giữ nguyên khi retry để không tạo lượt nhận diện mới. Nếu gửi `room_id`, nó phải khớp token. API hiện đọc `image`, `request_id`, `room_id`; các trường `device_id`, `purpose`, `captured_at` trong giao thức cũ chưa được view xử lý. Nhận diện thành công **chưa tăng occupancy**; chỉ báo người đã vào sau khi cảm biến xác nhận đi qua.

```python
config = requests.get(f"{BASE_URL}/api/iot/node/config/", headers=AUTH, timeout=10).json()
room_id: str = config["node"]["room_id"]

with open("face.jpg", "rb") as image:
    recognition = requests.post(
        f"{BASE_URL}/api/v1/recognitions", headers=AUTH,
        data={"request_id": "rec_unique_001", "room_id": room_id},
        files={"image": ("face.jpg", image, "image/jpeg")}, timeout=30,
    ).json()
if recognition["access"]["granted"] is True:
    person_id: str = recognition["person"]["id"]
    # Mở cửa cục bộ, sau đó chờ cảm biến xác nhận đi qua.

requests.post(
    f"{BASE_URL}/api/iot/telemetry/", headers=AUTH,
    json={"temperature_c": 28.5, "humidity": 62.0, "fire_detected": False},
    timeout=10,
).raise_for_status()

requests.post(
    f"{BASE_URL}/api/iot/door-exit/", headers=AUTH,
    data={"source": "infrared_sequence_confirmed"}, timeout=10,
).raise_for_status()
```

`door-exit` đọc `source` từ form field, nên dùng `data=`, không dùng `json=` nếu cần lưu đúng source. Chọn **MQTT occupancy/events** cho luồng đếm người chính; `door-exit` là alias HTTP đơn giản, không có `event_id` idempotent.

## 3. MQTT Pi ↔ server

Lấy `mqtt_topic_prefix` từ config, ví dụ `room/01`. Broker, TLS và tài khoản MQTT là cấu hình riêng; Bearer token HTTP không xác thực MQTT.

| Topic sau prefix | Hướng | JSON chính |
|---|---|---|
| `occupancy/events` | Pi → server | `event_id`: string duy nhất; `room_id`: string; `type`: `person_entered`/`person_exited`; `direction`: `in`/`out`; `delta`: 1/-1; `person_id`: `person_<id>`/null; `recognition_request_id`: string/null; `occurred_at`: ISO UTC |
| `sensors` | Pi → server | `room_id`, `temperature_c`: number, `humidity`: number, `fire_detected`: bool |
| `alerts` | Pi → server | `event_id`, `room_id`, `type`, `severity`, `detected_at`: ISO UTC |
| `command/result` | Pi → server | `command_id`, `device`: `light`/`fan`, `status`: `applied`/`failed`, `reported_value`: int 0–100; lỗi có `error` |
| `devices/state` | Pi → server | `room_id`, `devices`: `{"light":{"level":0},"fan":{"level":70}}`, `source` |
| `status` | Pi → server | `{"room_id":"room-01","status":"online"}` hoặc `offline` |
| `command` | server → Pi | `command_id`, `room_id`, `device`, `action="set_level"`, `value`: int 0–100, `expires_at`: ISO UTC |
| `occupancy/ack` | server → Pi | `event_id`, `room_id`, `status="recorded"`, `recorded_at`: ISO UTC |

Ví dụ người đã vào sau khi cảm biến xác nhận:

```json
{"event_id":"occ_unique_001","room_id":"room-01","type":"person_entered","direction":"in","delta":1,"person_id":"person_123","recognition_request_id":"rec_unique_001","source":"infrared_sequence_confirmed","occurred_at":"2026-12-07T08:00:00Z"}
```

Gửi `occupancy/events` QoS 1; retry với **cùng `event_id`** cho đến khi nhận `occupancy/ack` cùng ID. MQTT PUBACK chỉ xác nhận broker đã nhận, chưa chứng minh DB đã lưu. Pi nhận `command`, kiểm tra `room_id` và `expires_at`, điều khiển phần cứng, rồi publish `command/result` để server chuyển lệnh sang `APPLIED` hoặc `FAILED`.

## 4. WebSocket IoT cũ (tùy chọn)

`ws://<host>/ws/iot/node/?key=<NODE_API_KEY>` (hoặc `wss://`). Server gửi `NODE_CONNECTED` và lệnh; Pi có thể gửi JSON `{"type":"telemetry", ...}`, `{"type":"door_exit", ...}` hoặc `{"type":"ack","command_id":"...","ok":true}`. Nếu dùng MQTT v2, không gửi cùng một lượt ra/vào qua cả MQTT và WebSocket để tránh đếm lặp.
