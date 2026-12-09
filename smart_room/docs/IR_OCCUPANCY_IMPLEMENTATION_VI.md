# IR + servo + occupancy MQTT (ban prototype)

## Phan cung

| Vat tu | ESP32 DevKit WROOM-32 | Ghi chu |
|---|---|---|
| IR1 - ngoai cua | GPIO18 | Digital DO, gia dinh LOW = dang chan |
| IR2 - trong cua | GPIO19 | Digital DO, gia dinh LOW = dang chan |
| Servo | GPIO23 | Signal 3.3V, servo cap nguon 5V rieng, GND chung |
| Pi UART TX/RX | GPIO16 RX2, GPIO17 TX2 | Pi GPIO14 TX / GPIO15 RX; 3.3V only |

Goc **0° = khoa/dong**, **90° = mo**. PWM servo **800-1500 us**, 50Hz; di chuyen moi 20ms 1°. Day la ban dich dong servo theo goi y tu doan `gpiozero.AngularServo` cua ban, nhung **Servo dang do ESP32 quan ly**, khong dung Pi GPIO18. Chinh sua `SERVO_MIN_US`, `SERVO_MAX_US`, `SERVO_CLOSED_ANGLE`, `SERVO_OPEN_ANGLE` neu co khi/servo khac. Thu servo KHONG lap canh cua truoc. Khong dua dien 5V vao IO Pi/ESP32.

## FSM / trang thai

Servo:

- `CLOSED`: goc 0; nhan dien mat thanh cong tu Pi hoac IR2 co nguoi >=500ms moi duoc mo neu Pi dang chay.
- `OPENING`: di den 90 do; bo qua IR2 vi canh cua luot qua sensor; IR1 van ghi nhan.
- `OPEN`: nhan tin hieu IR1 va IR2. Neu IR2 chua thay 0 sau khi mo xong thi chua duoc xem la IR2 moi phat hien.
- `CLOSING`: di ve 0 do khi hai IR = 0 lien tuc it nhat 2s va da xac nhan luot hoac timeout 10s. Neu IR1 bi che trong luc dong thi mo lai. IR2 KHONG dang tin trong vung quet cua canh cua, nen khong du de chong kep.

Passage: `PASS_IDLE`, `WAIT_IR2` (IR1 truoc), `WAIT_IR1` (IR2 truoc), `ENTRY_PENDING`, `EXIT_PENDING`, `PASS_DONE`.

### Di vao

1. YuNet + D3 + HTTPS nhan dien. Web tra `access.granted=true`, `person.id` va `request_id`.
2. Pi cap `session_id=door_<id>` noi bo, ghi nho `person_id`,`recognition_request_id`, gui UART `open_door` den ESP32.
3. IR1 phat hien truoc. Vi nguoi co the dung tai IR1 trong khi Pi dang nhan dien, ESP32 chap nhan IR1 dang chan hoac IR1 phat hien gan day.
4. ESP32 mo Servo, mask IR2 trong khoang Servo di chuyen. Khi mo xong va IR2 tung o muc 0, doi IR2 `0->1->0`.
5. ESP32 gui UART `{"type":"entry_confirmed","session_id":"door_..."}`. Pi chi tao MQTT event neu `session_id` khop ban ghi nhan dien con hieu luc (toi da 30s). Moi lan mo cua chi phat toi da 1 su kien.
6. Hai IR = 0 lien tuc 2s thi Servo dong. IR1 hoac IR2 = 1 thi giu mo. Neu khong qua duoc cam bien thu hai, timeout 10s (tinh tu luc cua mo xong), dong khi hai IR da trong.

### Di ra

1. Khi cua dang dong va Pi dang chay, IR2 lien tuc =1 it nhat 500ms -> bat dau mo. Tin hieu nay duoc ghi nhan la IR2 dau tien.
2. Trong khi Servo quay, bo qua IR2 de khong doc nham canh cua. Doi IR1 `0->1->0`.
3. ESP32 gui UART `{"type":"exit_confirmed"}`. Pi publish `person_id=null`, `recognition_request_id=null`.
4. Hai IR 0 trong 2s -> dong Servo. Trong truong hop khong thay IR1, timeout 10s va chi dong sau khi ca hai IR thong thoang 2s.

Khi **ca hai IR =1**: khong dong. Neu mat tinh hieu Pi/nhan `lock_door`, servo se ve 0 do sau khi ca hai IR ve 0 va giu on dinh 2s. Cu dong cua den vi tri 0 do mat ~1.8s neu di tu 90 do. ESP32 heartbeat watchdog 3.5s, nen lenh dong van hoat dong neu Pi bi kill -9 hoac dung bat thuong. Khong the dam bao servo tu dong khoa neu ESP32 mat dien/loi PWM, hay co vat can.

## MQTT - JSON DEN SERVER GIU NGUYEN YEU CAU

Topic publish: `room/01/occupancy/events` (theo `MQTT_TOPIC_BASE=room/01`):

```json
{
  "event_id": "occ_001001",
  "room_id": "room-01",
  "type": "person_entered",
  "direction": "in",
  "delta": 1,
  "person_id": "person_123",
  "recognition_request_id": "rec_000101",
  "source": "infrared_sequence_confirmed",
  "occurred_at": "2026-11-25T06:30:01Z"
}
```

```json
{
  "event_id": "occ_001002",
  "room_id": "room-01",
  "type": "person_exited",
  "direction": "out",
  "delta": -1,
  "person_id": null,
  "recognition_request_id": null,
  "source": "infrared_sequence_confirmed",
  "occurred_at": "2026-11-25T06:35:15Z"
}
```

Subscribe `room/01/occupancy/ack`:

```json
{
  "event_id": "occ_001001",
  "room_id": "room-01",
  "status": "recorded",
  "recorded_at": "2026-11-25T06:30:02Z"
}
```

`event_id` thuc te dung chuoi `occ_` + UUID random, khong tao so dem tai Pi (tranh trung sau reboot). Pi phat MQTT QoS1, *khong retain*. Trước khi publish, Pi luu JSON vao `raspberry/data/occupancy_outbox.sqlite3`, retry ~5s neu chua ACK, giu nguyen event_id. Chi xoa khi nhan ACK khop `event_id`, `room_id` va `status=recorded`. Publish MQTT thanh cong chua dong nghia la backend da ghi database.

**Khong co backend server trong ZIP nay**. Viec backend dung unique key, anomaly `exit_at_zero`, `check_out_at`, tat quat/den do server phu trach; Pi khong can thiep database server.

## Xem camera truc tiep tren Raspberry Pi bang OpenCV

Chay tren **desktop Raspberry Pi** (co DISPLAY/Wayland, khong phai SSH headless):

```bash
cd raspberry
python main.py --camera
```

Cua so OpenCV hien camera, khung nhan dien YuNet, score, blur, yaw/pitch va trang thai nhan dien. Khi upload HTTPS, hinh van cap nhat. `q` hoac `Esc` dung gateway va yeu cau dong cua; `Ctrl+C` cung dung. `python main.py` chay gateway binh thuong khong GUI. Co the dat `CAMERA_WINDOW_ENABLED=true` trong `.env` de tu bat cua so.

**Khong con MJPEG server, khong con URL preview / port 8765.** `requirements.txt` dung `opencv-python` co GUI, khong dung `opencv-python-headless`; neu venv cu da cai headless thi go ra truoc khi cai GUI.

### Chay camera test doc lap khong can UART/MQTT/server

```bash
cd raspberry
python tools/camera_debug.py
python tools/camera_debug.py --min-blur 20 --max-yaw 50 --scan-period 0.5
```

Cac gia tri CLI chi co hieu luc trong lan debug do, khong tu sua `.env`. Can co Raspberry Pi desktop de hien `cv2.imshow()`.

## Kiem thu

```bash
cd raspberry
python -m unittest discover -s tests -v
```

Chua nap firmware tren ESP32, chua test servo/IR vat ly, khong co xac nhan tu server production. CHI su dung cho demo tabletop. Hai IR cua lối đi KHONG phat hien tat ca vat can trong vung quet canh cua, khong thay the cam bien an toan/chong kep chuyen dung. Cua thoat hiem that phai co co che thoat khan cap doc lap, khong duoc khoa khi Pi offline.

