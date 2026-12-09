# Kế hoạch & Kịch bản Kiểm thử — SpaceBook Smart Meeting Room IoT

> Tài liệu kiểm thử theo mô hình **Kim Tự Tháp Kiểm Thử (Test Pyramid)**: Unit → Integration → E2E.
> Bám theo các luật bất biến trong [`AGENTS.md`](../AGENTS.md).

---

## 0. Quy tắc bắt buộc trước khi chạy test

> **CẢNH BÁO AN TOÀN DỮ LIỆU**: `.env` trỏ tới **Supabase PostgreSQL thật**. Luôn ghi đè `DATABASE_URL` sang SQLite tạm, nếu không Django sẽ tạo/xóa test DB trên Supabase.

```powershell
$env:DATABASE_URL="sqlite:///test_local.sqlite3"; $env:USE_REDIS="False"
python manage.py test apps.iot apps.accounts apps.bookings apps.notifications apps.equipments
python manage.py test apps.ai_agent
Remove-Item Env:\DATABASE_URL, Env:\USE_REDIS -ErrorAction SilentlyContinue
Remove-Item "test_local.sqlite3*" -Force -ErrorAction SilentlyContinue

# Mobile
cd mobile; flutter test

# Kiểm tra hệ thống
python manage.py check
```

| Nguyên tắc | Mô tả |
|---|---|
| Không gọi dịch vụ ngoài | Mock Hugging Face `/extract_single`, OpenAI/LLM, Supabase Storage, MQTT broker, SMTP |
| Không dữ liệu giả | Không assert hay fallback số mặc định (`26.5°C`, `62%`) khi node offline |
| Celery | Test dùng chế độ eager / gọi trực tiếp hàm service |
| Channels | Dùng `InMemoryChannelLayer` thay Redis |
| `test_overlaps` | Skip `select_for_update` trên SQLite là **bình thường** |

---

## 1. Tổng quan Kim Tự Tháp

| Tầng | Mục tiêu | Công cụ | Tỉ lệ | Khi nào chạy |
|---|---|---|---|---|
| **Unit** | Hàm/logic độc lập, mock toàn bộ I/O | `SimpleTestCase`, `unittest.mock`, `flutter test` | ~70% | Mỗi lần sửa code |
| **Integration** | View ↔ ORM ↔ Service ↔ MQTT/WebSocket/Celery | `TestCase`, `TransactionTestCase`, `Client`, `WebsocketCommunicator` | ~20% | Trước khi merge |
| **E2E** | Luồng người dùng hoàn chỉnh UI/API | `StaticLiveServerTestCase` (+ Playwright cho UI), Flutter `integration_test` | ~10% | Trước khi release/demo |

**Chú thích trạng thái:** ✅ Đã có test · 🟡 Có một phần · ⬜ Cần viết

---

## 2. Hiện trạng test trong repo

| File | Class | Nội dung đã phủ |
|---|---|---|
| `apps/iot/tests.py` | `SmartMeetingRoomProtocolV2Tests` | room-01 only + không door; recognition v2 không tăng occupancy trước IR; AJAX light/fan + sync MQTT; throttle cảm biến 1 phút + cảnh báo cháy + sync LLM; quyền xem host vs user; MQTT status `online` boolean; chặn replay `request_id` khác phòng; JSON mobile |
| `apps/ai_agent/tests.py` | `RouterAndGraphTests`, `ToolValidationAndPermissionsTests`, `APIValidationTests`, `ModalQwenConfigTests` | Router tiếng Việt, nhánh graph, IoT tắt mặc định, validate thiết bị/mức, chặn quyền, door cần xác nhận, chat chưa login, timeout 504, demo mode |
| `apps/bookings/tests.py` | `SpaceBookCoreTests` | Login + RBAC, phát hiện trùng + duyệt |
| `apps/bookings/test_overlaps.py` | `BookingOverlapTests` | Duyệt & đổi giờ đồng thời |
| `apps/accounts/tests.py` | `MobileQrFaceEnrollTests` | QR session + enroll mobile; update/delete Face ID |
| `apps/notifications/tests.py` | `NotificationQueueTests` | Enqueue/process; trang admin queue |
| `apps/equipments/tests.py` | `EquipmentImportTests` | Import CSV |
| `mobile/test/*.dart` | — | Invitations tab, Profile tab, Voice AI module, widget cơ bản |

---

## 3. TẦNG 1 — UNIT TESTS

### 3.1 Bookings — `apps/bookings/services.py`

Logic thật: `overlapping_bookings()` lọc `start_at < end AND end_at > start` với trạng thái `Duyệt`, `Chưa Duyệt`, `Dự bị`. `slot_availability()` trả `available` / `pending_overlap` / `booked`.

| ID | Kịch bản | Đầu vào | Kết quả mong đợi | TT |
|---|---|---|---|---|
| U-BK-01 | Slot trống | Không có booking | `state='available'` | ⬜ |
| U-BK-02 | Trùng với booking **đã duyệt** | 1 booking `Duyệt` giao giờ | `state='booked'`, `ranges` chứa giờ booking | 🟡 |
| U-BK-03 | Trùng với booking **chờ duyệt** | 1 booking `Chưa Duyệt` | `state='pending_overlap'` (vẫn cho đăng ký) | ⬜ |
| U-BK-04 | Sát giờ (biên) | Booking cũ 9:00–10:00, mới 10:00–11:00 | Không trùng → `available` | ⬜ |
| U-BK-05 | Bao trùm / nằm trong | Cũ 9:00–12:00, mới 10:00–11:00 và ngược lại | Trùng | ⬜ |
| U-BK-06 | Booking đã hủy / từ chối | Trạng thái ngoài 3 trạng thái trên | Không chặn slot | ⬜ |
| U-BK-07 | `exclude_id` khi đổi giờ | Đổi giờ chính booking đó | Không tự trùng với chính nó | ⬜ |
| U-BK-08 | Khác phòng cùng giờ | `hall_id` khác | Không trùng | ⬜ |
| U-BK-09 | `notify_displaced_bookings()` | Duyệt 1 booking, có 2 booking chờ trùng giờ | Tạo `NotificationQueue` `CONFLICT_ALERT` cho 2 người kia, `action_url=/bookings/<id>/reschedule/`; không gửi cho booking `Duyệt` | ⬜ |
| U-BK-10 | Validate thời gian form | `start >= end`, thời điểm quá khứ | Form báo lỗi, không lưu | ⬜ |

### 3.2 IoT — `apps/iot/automation.py`, `apps/iot/views.py`

| ID | Kịch bản | Kết quả mong đợi | TT |
|---|---|---|---|
| U-IOT-01 | `hall_supports_iot(hall)` với `hall_id=1` | `True` | 🟡 |
| U-IOT-02 | `hall_supports_iot` với phòng khác, không có `RaspberryNode` | `False` | 🟡 |
| U-IOT-03 | `ensure_hall_iot_setup_if_needed(hall khác)` | **Không** tạo `RaspberryNode` / `IoTDevice` | ⬜ |
| U-IOT-04 | Thiết bị của room-01 | Đúng 4 loại: `LIGHT_PWM`, `FAN_DC`, `DHT_SENSOR`, `FIRE_SENSOR`; **không** có `RELAY_LOCK` | ✅ |
| U-IOT-05 | `build_hall_live_state()` khi `node.is_online=False` | Nhiệt độ, độ ẩm, mức đèn/quạt, occupancy đều là `None` — không có số mặc định | ⬜ |
| U-IOT-06 | `build_hall_live_state()` khi online nhưng chưa có `SensorReading` | Giá trị cảm biến `None`, không bịa số | ⬜ |
| U-IOT-07 | `build_hall_live_state()` online có dữ liệu | Trả đúng reading mới nhất | ⬜ |
| U-IOT-08 | Gói lệnh MQTT gửi xuống thiết bị | Có **cả** key `value` **và** `payload` | ⬜ |
| U-IOT-09 | Payload MQTT sai JSON / thiếu trường | Bỏ qua, ghi log, không crash handler | ⬜ |
| U-IOT-10 | MQTT status `online` là boolean / chuỗi | Parse đúng `is_online` | ✅ |
| U-IOT-11 | Throttle lưu cảm biến 1 phút | Nhiều message trong 1 phút → chỉ lưu 1 `SensorReading` | ✅ |

### 3.3 Accounts — `apps/accounts/`

| ID | Kịch bản | Kết quả mong đợi | TT |
|---|---|---|---|
| U-AC-01 | Decorator RBAC: chưa đăng nhập | Redirect login | 🟡 |
| U-AC-02 | Decorator RBAC: `User` vào trang admin | Bị chặn (403/redirect) | 🟡 |
| U-AC-03 | `pose_service`: landmark nhìn thẳng / trái / phải | Nhận đúng góc; ảnh không có mặt → báo lỗi | ⬜ |
| U-AC-04 | `face_service`: mock HF trả embedding | Lưu đúng; HF lỗi/timeout → báo lỗi, không lưu nửa vời | ⬜ |
| U-AC-05 | `_discard_submission(user)` | Xóa submission cũ và file liên quan | ⬜ |

### 3.4 Notifications — `apps/notifications/services.py`

| ID | Kịch bản | Kết quả mong đợi | TT |
|---|---|---|---|
| U-NT-01 | `enqueue_broadcast_batch()` với N người nhận | Tạo đủ N item, chia batch đúng kích thước | ⬜ |
| U-NT-02 | Danh sách người nhận rỗng | Không tạo item, không lỗi | ⬜ |
| U-NT-03 | Gửi email lỗi (mock SMTP raise) | Item `FAILED`, có thể retry | ⬜ |

### 3.5 AI Agent — `apps/ai_agent/`

| ID | Kịch bản | Kết quả mong đợi | TT |
|---|---|---|---|
| U-AI-01 | Router: "bật đèn", "đèn mức 50", câu phủ định | Route đúng intent; phủ định không thực thi | ✅ |
| U-AI-02 | Tool IoT khi `AI_AGENT_*` tắt | Bị từ chối mặc định | ✅ |
| U-AI-03 | Thiết bị / mức không hợp lệ | Bị từ chối | ✅ |
| U-AI-04 | Không có quyền với phòng | Chặn điều khiển | ✅ |
| U-AI-05 | Yêu cầu mở cửa | Chỉ chuyển sang xác nhận, không thực thi trực tiếp | ✅ |
| U-AI-06 | Import vòng | `import apps.ai_agent.services` rồi `apps.ai_agent.graph` (và ngược lại) không lỗi `ImportError` | ⬜ |
| U-AI-07 | Thiếu `ALEX_API_KEY` | Chạy demo mode | ✅ |

### 3.6 Mobile Flutter — `mobile/test/`

| ID | Kịch bản | TT |
|---|---|---|
| U-MB-01 | Invitations tab hiển thị / chấp nhận / từ chối | ✅ |
| U-MB-02 | Profile tab | ✅ |
| U-MB-03 | Voice AI module | ✅ |
| U-MB-04 | Parse JSON `hall_detail` khi cảm biến `null` → hiện "Không nhận được" | ⬜ |
| U-MB-05 | Parse JSON `/api/mobile/data/` | ⬜ |

---

## 4. TẦNG 2 — INTEGRATION TESTS

### 4.1 Booking ↔ Notification ↔ RBAC

| ID | Kịch bản | Các bước | Kết quả mong đợi | TT |
|---|---|---|---|---|
| I-BK-01 | Đặt phòng hợp lệ | User `POST /bookings/` | Tạo `Booking` `Chưa Duyệt` | ✅ |
| I-BK-02 | Admin duyệt | `POST /admin/bookings/<id>/` → `Duyệt` | Trạng thái đổi; chủ booking có notification; booking chờ trùng giờ nhận `CONFLICT_ALERT` | 🟡 |
| I-BK-03 | User thường gọi API duyệt | User `POST /admin/bookings/<id>/` | Bị chặn, trạng thái không đổi | ⬜ |
| I-BK-04 | Duyệt đồng thời 2 booking trùng | 2 luồng song song | Chỉ 1 booking `Duyệt` | ✅ (skip lock trên SQLite) |
| I-BK-05 | `GET /bookings/availability/` | Query theo phòng + giờ | JSON `state` đúng như U-BK-01..03 | ⬜ |
| I-BK-06 | Đổi giờ `/bookings/<id>/reschedule/` | Chủ booking đổi giờ | Cập nhật đúng; người khác không đổi được | ⬜ |
| I-BK-07 | Thêm/xóa người tham gia | Host thêm/xóa; người khác thử | Host thành công; người khác bị chặn | ⬜ |
| I-BK-08 | Phản hồi lời mời | `GET/POST /bookings/invite/<token>/` | Token đúng → chấp nhận/từ chối; token sai → 404 | ⬜ |
| I-BK-09 | `GET /api/mobile/data/` | Đã login / chưa login | JSON đúng cấu trúc / 401-302 | ⬜ |

### 4.2 IoT Protocol v2.0 — Raspberry ↔ Web

`POST /api/v1/recognitions` (multipart: `image`, `request_id`, `room_id`, `device_id`, `purpose`, `captured_at`; header `Authorization: Bearer <DEVICE_TOKEN>`). Mock Hugging Face `/extract_single`.

| ID | Kịch bản | Kết quả mong đợi | TT |
|---|---|---|---|
| I-IOT-01 | Thiếu / sai Bearer token | `401` | ⬜ |
| I-IOT-02 | `room_id` không khớp token | `403` | ⬜ |
| I-IOT-03 | Khuôn mặt khớp, có cuộc họp đang diễn ra, đã nhận lời mời | `access.granted=true`, reason `authorized`; **occupancy không tăng** | ✅ |
| I-IOT-04 | Mặt lạ | `unknown_face`, ghi `AccessEvent` | ⬜ |
| I-IOT-05 | Không có mặt trong ảnh | `no_face` | ⬜ |
| I-IOT-06 | Không có cuộc họp | `no_active_meeting` | ⬜ |
| I-IOT-07 | Không được mời | `not_invited` | ⬜ |
| I-IOT-08 | Được mời nhưng chưa chấp nhận | `invite_not_accepted` | ⬜ |
| I-IOT-09 | Gửi lại cùng `request_id` cùng phòng | Trả kết quả cũ (idempotent), không tạo event mới | ⬜ |
| I-IOT-10 | `request_id` đã dùng ở phòng khác | `403`, `invalid_request_id` | ✅ |
| I-IOT-11 | Sau khi granted, MQTT `person_entered` (IR_OUT → IR_IN) | Occupancy +1, tạo `OccupancyEvent` | ✅ |
| I-IOT-12 | Granted → `AttendanceLog` | Ghi nhận điểm danh cho đúng booking | ⬜ |
| I-IOT-13 | `POST /api/iot/door-exit/` | Ghi người ra, occupancy -1, không âm | ⬜ |
| I-IOT-14 | `POST /api/iot/telemetry/` | Lưu reading; sai token → 401 | ⬜ |
| I-IOT-15 | `GET /api/iot/node/config/` | Trả cấu hình đúng node theo token | ⬜ |

### 4.3 IoT điều khiển & trạng thái realtime

| ID | Kịch bản | Kết quả mong đợi | TT |
|---|---|---|---|
| I-IOT-20 | Host điều khiển đèn/quạt qua AJAX | Tạo `DeviceCommand`, publish MQTT (mock) với `value` + `payload` | ✅ |
| I-IOT-21 | Điều khiển bằng JSON body (mobile) | Như trên | ✅ |
| I-IOT-22 | `GET /iot/halls/1/?format=json` và `Accept: application/json` | Trả JSON | ✅ |
| I-IOT-23 | Điều khiển khi node offline | Bị từ chối, không publish | ⬜ |
| I-IOT-24 | Điều khiển phòng không phải room-01 | Bị từ chối | ⬜ |
| I-IOT-25 | Gửi `device=door` | Bị từ chối | ⬜ |
| I-IOT-26 | User thường (không phải host) điều khiển | Bị chặn | 🟡 |
| I-IOT-27 | `GET /api/iot/halls/1/live-state/` offline | Mọi giá trị cảm biến/thiết bị/occupancy `null` | ⬜ |
| I-IOT-28 | `GET /api/iot/live-overview/` | Chỉ có room-01; offline → `null` | ⬜ |
| I-IOT-29 | Cảm biến lửa phát hiện cháy | Tạo `IoTAlert`, đẩy thông báo | ✅ |
| I-IOT-30 | Admin CRUD thiết bị `/admin/iot-devices/` | Tạo `RELAY_LOCK`/door bị từ chối; tạo cho phòng khác bị từ chối | ⬜ |

### 4.4 WebSocket (Channels)

Dùng `channels.testing.WebsocketCommunicator`, `CHANNEL_LAYERS = InMemoryChannelLayer`.

| ID | Kịch bản | Kết quả mong đợi | TT |
|---|---|---|---|
| I-WS-01 | Kết nối consumer IoT khi đã login | Kết nối thành công | ⬜ |
| I-WS-02 | Kết nối khi chưa login | Bị đóng kết nối | ⬜ |
| I-WS-03 | Có MQTT trạng thái thiết bị | Client đang nghe phòng nhận được broadcast | ⬜ |
| I-WS-04 | Notification consumer | Có thông báo mới → client nhận được | ⬜ |

### 4.5 Accounts — Face ID

| ID | Kịch bản | Kết quả mong đợi | TT |
|---|---|---|---|
| I-AC-01 | QR session → enroll mobile 3 góc | Tạo submission, QR status đổi | ✅ |
| I-AC-02 | User cập nhật / xóa Face ID | Đúng dữ liệu | ✅ |
| I-AC-03 | Admin duyệt `FaceSubmission` | Embedding được kích hoạt cho user | ⬜ |
| I-AC-04 | Admin từ chối `FaceSubmission` | Submission bị loại, user được báo | ⬜ |
| I-AC-05 | User thường gọi URL duyệt | Bị chặn | ⬜ |
| I-AC-06 | Token QR hết hạn / sai | Từ chối | ⬜ |
| I-AC-07 | `check-pose` sai góc | Trả lỗi, yêu cầu chụp lại | ⬜ |

### 4.6 Notifications

| ID | Kịch bản | Kết quả mong đợi | TT |
|---|---|---|---|
| I-NT-01 | Enqueue + process | Trạng thái `SENT` | ✅ |
| I-NT-02 | Admin broadcast `/admin/notifications/broadcast/` | Tạo batch; `/batch-progress/` trả tiến độ (mock Redis) | ⬜ |
| I-NT-03 | Retry item lỗi | `/admin/notifications/<id>/retry/` → xử lý lại | ⬜ |
| I-NT-04 | `GET /api/notifications/` + `mark-read` | Chỉ thấy thông báo của mình; đánh dấu đã đọc đúng | ⬜ |

### 4.7 AI Agent API

| ID | Kịch bản | Kết quả mong đợi | TT |
|---|---|---|---|
| I-AI-01 | `POST /api/agent/chat/` chưa login | 401/403 | ✅ |
| I-AI-02 | Chat hợp lệ (mock LLM) | JSON trả lời | ✅ |
| I-AI-03 | `hall` là boolean | 400 | ✅ |
| I-AI-04 | LLM timeout | 504 | ✅ |
| I-AI-05 | Hỏi phòng trống (mock LLM gọi tool) | Câu trả lời đúng dữ liệu trong test DB | 🟡 |
| I-AI-06 | `GET /api/agent/health/` | 200 | ⬜ |

### 4.8 Equipments & Reports

| ID | Kịch bản | Kết quả mong đợi | TT |
|---|---|---|---|
| I-EQ-01 | Import CSV hợp lệ | Tạo thiết bị | ✅ |
| I-EQ-02 | CSV sai cột / trùng dữ liệu | Báo lỗi, không tạo rác | ⬜ |
| I-EQ-03 | CRUD thiết bị (chỉ Admin) | User thường bị chặn | ⬜ |
| I-RP-01 | `/reports/export/` | Trả file `.xlsx` hợp lệ | ⬜ |

---

## 5. TẦNG 3 — END-TO-END TESTS

**Cách dựng:** `StaticLiveServerTestCase` (server Django thật + SQLite). Raspberry được giả lập bằng HTTP request + gọi trực tiếp MQTT handler. Playwright chỉ cần cho các kịch bản kiểm tra giao diện (E2E-02, E2E-03).

> Playwright là thư viện mới → để trong `requirements-dev.txt`, **không** thêm vào `requirements.txt` (Docker production).

### E2E-01 — Vòng đời đặt phòng

| Bước | Hành động | Kỳ vọng |
|---|---|---|
| 1 | User đăng nhập → `/bookings/create/` | Form hiện ra |
| 2 | Chọn phòng, giờ trống → gửi | Chuyển tới `/my-bookings/`, trạng thái `Chưa Duyệt` |
| 3 | Admin đăng nhập → `/admin/bookings/` → Duyệt | Trạng thái `Duyệt` |
| 4 | User tải lại / nhận WebSocket | Thấy `Duyệt` + chuông thông báo tăng |

### E2E-02 — IoT room-01: offline & online (UI)

| Bước | Hành động | Kỳ vọng |
|---|---|---|
| 1 | Node offline → host mở `/iot/halls/1/` | Mọi ô cảm biến hiện **"Không nhận được"**, nút điều khiển `disabled` |
| 2 | Giả lập MQTT status online + telemetry | UI cập nhật số thật (không phải `26.5`/`62`) |
| 3 | Host bật đèn mức 70 | Gửi lệnh; UI cập nhật sau phản hồi |
| 4 | Giả lập node offline lại | UI trở về "Không nhận được" |
| 5 | Kiểm tra trang | **Không** có nút/thiết bị cửa |

### E2E-03 — Chặn trùng & phân quyền

| Bước | Hành động | Kỳ vọng |
|---|---|---|
| 1 | User B chọn giờ đã có booking `Duyệt` | Hiện "Phòng đã được đặt", không tạo booking |
| 2 | User B chọn giờ chỉ có booking chờ | Hiện "Có yêu cầu khác đang chờ", vẫn cho đăng ký |
| 3 | User thường vào `/admin/bookings/`, `/admin/accounts/` | Bị chặn |
| 4 | User thường mở `/iot/halls/1/` khi không phải host | Không thấy nút điều khiển |

### E2E-04 — Raspberry ra/vào phòng (API)

| Bước | Hành động | Kỳ vọng |
|---|---|---|
| 1 | Tạo booking `Duyệt` đang diễn ra, user đã nhận lời mời, có Face ID | — |
| 2 | Pi gọi `/api/v1/recognitions` (mock HF khớp) | `granted=true`, occupancy chưa đổi |
| 3 | Gửi MQTT `person_entered` | Occupancy = 1, có `AttendanceLog` |
| 4 | Pi gọi `/api/iot/door-exit/` | Occupancy = 0 |
| 5 | `GET /api/iot/halls/1/live-state/` | Phản ánh đúng các bước trên |

### E2E-05 — Mobile (tùy chọn)

Flutter `integration_test` chạy trên emulator, trỏ tới server test: đăng nhập → tab Invitations → chấp nhận lời mời → mở chi tiết room-01 → node offline thì hiện "Không nhận được".

---

## 6. Kiểm thử thủ công bổ sung (trước demo)

| ID | Nội dung | Cách làm |
|---|---|---|
| M-01 | Kiểm tra template | `python manage.py check`; rà soát không có `{% if %}` bên trong thuộc tính HTML |
| M-02 | Static | Sau khi sửa `static/js/*`, `static/css/*` → `python manage.py collectstatic --noinput`, kiểm tra trên trình duyệt |
| M-03 | Phần cứng thật | Pi + ESP32 kết nối MQTT broker thật: quét mặt → cửa mở (trên Pi), IR đếm người, DHT, cảm biến lửa |
| M-04 | Rút điện / ngắt mạng Pi | Web chuyển sang "Không nhận được" trong thời gian timeout |
| M-05 | Giọng nói AI trên mobile | Ra lệnh "bật đèn" → đèn thật thay đổi |

---

## 7. Lộ trình triển khai

| Bước | Việc | Ưu tiên |
|---|---|---|
| 1 | Chạy bộ test hiện có (mục 0) để lấy baseline | Cao |
| 2 | Viết các test luật bất biến: U-IOT-03, 05, 06, 08; U-AI-06; I-IOT-23..25, 27, 28, 30 | **Cao nhất** |
| 3 | Bổ sung Protocol v2: I-IOT-01, 02, 04..09, 12..15 | Cao |
| 4 | Booking biên + phân quyền: U-BK-*, I-BK-03, 05..09 | Cao |
| 5 | Face review, notifications, WebSocket: I-AC-03..07, I-NT-02..04, I-WS-* | Trung bình |
| 6 | E2E-04 (API, không cần thư viện mới), E2E-01, E2E-03 | Trung bình |
| 7 | E2E-02 với Playwright + mobile `integration_test` | Thấp |

### Tiêu chí hoàn thành

- Toàn bộ test pass với SQLite (mục 0), `python manage.py check` không lỗi, `flutter test` pass.
- 100% luật bất biến trong `AGENTS.md` có ít nhất 1 test.
- Không test nào gọi mạng thật (Supabase, HF, LLM, MQTT broker, SMTP).
