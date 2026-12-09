# Kiến trúc & Luồng hoạt động — SpaceBook AI Agent (`apps/ai_agent`)

Tài liệu này mô tả cấu trúc **LangGraph StateGraph**, các **node**, **trạng thái (`AgentState`)**, **công cụ (`tools`)**, và **luồng thực thi** của module Trợ lý AI trong `apps/ai_agent/`.

---

## 1. Các Endpoint API (`apps/ai_agent/urls.py` & `views.py`)

| Endpoint | Method | Xác thực | Chức năng |
|---|---|---|---|
| `/api/agent/health/` | `GET` | Không | Kiểm tra trạng thái service, cấu hình LLM và thiết lập CSRF cookie |
| `/api/agent/chat/` | `POST` | User đăng nhập + `can_use_agent_in_hall(user, hall_id)` | Xử lý văn bản/transcript từ Web hoặc Mobile cho đúng phòng đang có lịch `Duyệt` |
| `/api/agent/device/chat/` | `POST` | `Authorization: Bearer <api_key>` (`RaspberryNode`) | Xử lý câu lệnh văn bản từ Raspberry Pi (gắn cứng với phòng của node, không nhận `hall_id`/`room_id` từ payload) |
| `/api/agent/stt/` | `POST` | User đăng nhập + `can_use_agent_in_hall` | Chuyển giọng nói (audio file <= 10MB) thành văn bản qua `voice_service.transcribe_audio` |
| `/api/agent/tts/` | `POST` | User đăng nhập | Chuyển văn bản trả lời (<= 1000 ký tự) thành âm thanh MP3 (`audio/mpeg`) |

---

## 2. Sơ đồ đồ thị LangGraph (`apps/ai_agent/graph/builder.py`)

```mermaid
flowchart TD
    START((START)) --> route["route_node<br/>(Phân loại intent)"]

    route -- "intent = error" --> END((END))
    route -- "light, fan, iot_status, door_unlock" --> iot_tool["iot_tool_node"]
    route -- "list_halls, hall_info" --> hall_tool["hall_tool_node"]
    route -- "my_bookings, hall_schedule" --> booking_tool["booking_tool_node"]
    route -- "meeting_info" --> meeting_tool["meeting_tool_node"]
    route -- "chat (mặc định)" --> chat["chat_node<br/>(Hội thoại Qwen3-8B)"]

    iot_tool --> synthesize["synthesize_node<br/>(Tổng hợp câu trả lời)"]
    hall_tool --> synthesize
    booking_tool --> synthesize
    meeting_tool --> synthesize
    synthesize --> END

    chat -- "recheck_control = True<br/>(LLM tự nhận đã điều khiển)" --> iot_tool
    chat -- "recheck_control = False" --> END
```

---

## 3. Trạng thái dùng chung — `AgentState` (`apps/ai_agent/graph/state.py`)

`AgentState` là `TypedDict(total=False)` truyền xuyên suốt giữa các node:

- **Ngữ cảnh đầu vào**:
  - `text`: Câu lệnh / transcript người dùng nói hoặc gõ.
  - `user_id` / `device_node_id`: Danh tính người gọi (chỉ 1 trong 2 được đặt).
  - `hall_id`, `hall_name`: ID/tên phòng họp đích.
  - `session_id`: Mã phiên hội thoại để lưu lịch sử.
  - `confirm_action`: Cờ xác nhận (dùng cho thao tác nhạy cảm như mở cửa).
  - `messages`: Lịch sử tối đa 10 tin nhắn gần nhất lấy từ cache.
- **Kết quả phân loại & định tuyến**:
  - `intent`: Một trong `chat`, `list_halls`, `hall_info`, `iot_status`, `light`, `fan`, `door_unlock`, `my_bookings`, `hall_schedule`, `meeting_info`, hoặc `error`.
  - `level`: Mức PWM `0–100` (nếu là lệnh `light` / `fan`).
  - `recheck_control`: Cờ cho phép nhảy từ `chat_node` sang `iot_tool_node` nếu LLM tuyên bố đã bật/tắt thiết bị.
- **Kết quả thực thi & đầu ra**:
  - `tool_name`, `tool_result`, `action`, `reply_text`, `data`, `success`, `error`, `error_code`.
  - `llm_latency_ms`, `tool_latency_ms`: Thời gian xử lý LLM và tool (ms).

---

## 4. Chi tiết từng Node (`apps/ai_agent/graph/nodes.py`)

### 4.1. `route_node` (Phân loại Intent)
- Gọi `classify(text)` trong `graph/router.py`:
  1. **Kiểm tra phủ định (`_is_negative_control`)**: Các câu như *"đừng bật đèn"*, *"không tắt quạt"* bị ép về `intent = 'chat'` để tránh điều khiển nhầm.
  2. **Rule-based ưu tiên cho lệnh rõ ràng (`heuristic_route`)**: Các lệnh điều khiển trực tiếp (`light`, `fan`, `door_unlock`) được định tuyến cục bộ ngay (không tốn thời gian gọi LLM).
  3. **Gọi LLM (`Qwen/Qwen3-8B`)** cho các câu gián tiếp/tự nhiên (ví dụ *"phòng tối quá"*, *"hơi nóng"*) để phân loại vào 10 intent hợp lệ và trích xuất `level` (`0–100`), `hall_name`.
  4. **Fallback an toàn**: Nếu `LLMUpstreamError` / `LLMConfigurationError` -> dùng `heuristic_route`. Nếu `LLMTimeoutError` -> trả `intent = 'error'`, `error_code = 'llm_timeout'` và kết thúc (`END`).

### 4.2. `iot_tool_node` (Trạng thái & Điều khiển IoT)
- **Khi actor là thiết bị Pi (`device_node_id != None`)**:
  - `iot_status` → `device_iot_status(node_id)`
  - `light` / `fan` → `device_set_level(node_id, intent, level)` (trả `light_dry_run` hoặc `light_control` / `light_rejected`).
  - `door_unlock` → Từ chối (`permission_denied`, không cho mở cửa qua giọng nói).
- **Khi actor là User (`user_id != None`)**:
  - `iot_status` → `get_hall_iot_status(...)`
  - `door_unlock` → `issue_door_unlock_command(...)` (yêu cầu `confirmed=True`, nếu chưa xác nhận trả `door_confirmation_required`).
  - `light` / `fan` → `issue_level_command(...)` (kiểm tra quyền, giá trị `0–100`, cờ `AI_AGENT_IOT_ENABLED`).

### 4.3. `hall_tool_node` (Thông tin phòng họp)
- Với Pi (`device_node_id`): chỉ trả thông tin phòng của chính node đó (`device_hall_info`).
- Với User: `hall_info` → `get_hall_detail(...)`; `list_halls` → `list_halls(...)`.

### 4.4. `booking_tool_node` (Lịch đặt phòng)
- Với Pi (`device_node_id`): `hall_schedule` → `device_schedule(node_id)`; `my_bookings` → trả `user_required` (Pi không định danh user).
- Với User: `hall_schedule` → `check_hall_availability(...)`; `my_bookings` → `get_my_bookings(...)`.

### 4.5. `meeting_tool_node` (Cuộc họp & Điểm danh)
- Với Pi: `device_meeting_info(node_id)`.
- Với User: Gọi `get_meeting_participants_and_attendance(...)`; nếu chưa có cuộc họp đang diễn ra thì fallback sang `get_active_or_upcoming_meeting(...)`.

### 4.6. `chat_node` (Hội thoại tự do & Cơ chế chống bịa lệnh)
- Gọi `chat_reply(text, history)` với `SYSTEM_PROMPT_ALEXA`.
- **Kiểm tra `claims_control_completed(reply)`**:
  - Nếu LLM trả lời kiểu *"Đã bật đèn rồi"* trong khi chưa chạy qua `iot_tool_node`:
    - Gọi `classify_claimed_control(text, reply)` để trích xuất proposal (`intent`, `level`).
    - Nếu trích xuất hợp lệ → đặt `recheck_control = True` và chuyển hướng sang `iot_tool_node` để thực thi thật.
    - Nếu không trích xuất được → trả `action = 'control_not_executed'`, yêu cầu người dùng nói lại rõ tên thiết bị.

### 4.7. `synthesize_node` (Tổng hợp câu trả lời tiếng Việt)
- Tạo câu trả lời an toàn mặc định qua `_deterministic_tool_reply(action, result)`.
- **Bỏ qua LLM (`skip_llm = True`)** đối với:
  - Kết quả lỗi (`not ok`)
  - Các hành động ghi/điều khiển IoT (`light*`, `fan*`, `door*`) — tuyệt đối không để LLM diễn giải lại trạng thái bật/tắt thiết bị.
  - Khi chưa cấu hình LLM.
- Với các truy vấn đọc dữ liệu (`hall_info`, `iot_status`, `my_bookings`, `hall_schedule`, `meeting_info`) khi `ok=True` và LLM sẵn sàng: dùng `TOOL_SYNTHESIS_PROMPT` tóm tắt tự nhiên bằng tiếng Việt (nếu LLM lỗi/timeout thì fallback về `fallback_reply`).

---

## 5. Luồng điều phối tổng thể (`services/agent_service.py`)

1. **Kiểm tra đầu vào & Quyền phòng**:
   - Web/Mobile: `views.chat` xác thực user + gọi `can_use_agent_in_hall(request.user, hall_id)` (yêu cầu user là người đặt hoặc thành viên `ACCEPTED` của cuộc họp `Duyệt` đang diễn ra hoặc sắp bắt đầu trong 30 phút).
   - Raspberry Pi: `views.device_chat` xác thực Bearer token của `RaspberryNode`, khóa cứng `hall_id = node.hall_id`.
2. **Nạp lịch sử phiên (`cache`)**:
   - Key: `ai_agent:history:{actor}:{hall_id}:{session_id}` (TTL 30 phút, giữ tối đa 10 message).
3. **Thực thi đồ thị**: `get_agent_graph().invoke(initial_state)`.
4. **Hậu kiểm chống ảo giác (`Anti-hallucination guard`)**:
   - Sau khi graph chạy xong, `run_agent()` kiểm tra lại một lần nữa: nếu `tool_result.get('code') != 'executed'` mà `claims_control_completed(reply_text)` vẫn `True` → ghi đè `success = False`, `action = 'control_not_executed'` để đảm bảo Agent không bao giờ báo láo đã bật/tắt thiết bị.
5. **Lưu cache & Trả JSON**: Nếu `success=True`, lưu cặp `(user, assistant)` vào cache và trả JSON (`reply_text`, `action`, `data`, `request_id`, ...).
