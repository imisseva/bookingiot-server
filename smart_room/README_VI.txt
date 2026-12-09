SMART MEETING ROOM - RASPBERRY PI + ESP32
BAN PHASE 1 - CAP NHAT MQTT THEO SU KIEN (2026-11-20)
=========================================

MUC TIEU HIEN TAI
-----------------
[DA CODE] Camera -> YuNet ONNX -> D3 ONNX (landmarks98 + pose)
          -> 5-point ArcFace align 112x112 -> HTTPS POST Web.
[DA CODE] Web MQTT TLS -> Pi -> UART -> ESP32 -> PWM fan/light
          -> ESP32 ACK -> Pi MQTT result + state (Web Server TU cap nhat DB; Pi KHONG dung DB).
[DA CODE] DHT11 nhiet do, digital fire detection, servo dong theo IR + timeout 10s, 0 do khoa.
[DA CODE] MQTT status/LWT, sensor telemetry theo .env, local fire event.
[DA CODE] MQTT command/result moi lenh; fan/light state chi gui khi doi
          hoac sau khi MQTT ket noi lai (khong gui state dinh ky).
[DA CODE] Hai IR truoc/sau cua: FSM entry/exit + MQTT occupancy/events + ACK/retry.
[CHO SAU] LLM Qwen3-1.7B, thu am, STT, TTS.
[CHO SAU] WebRTC remote streaming vi can giao thuc signaling phia Web.
          Co san cua so OpenCV hien tai tren Pi, MAC DINH TAT.

CAU TRUC THU MUC
-----------------
smart_room_complete/
  raspberry/
    main.py                      chay toan bo gateway
    config.py                    load & validate .env (sensor interval)
    .env                         mau config (CAN DIEN TOKEN/URL THUC)
    .env.example                 ban mau de copy (MQTT_SENSOR_INTERVAL_SEC)
    .gitignore
    requirements.txt
    vision/
      camera.py                  mot luong VideoCapture
      yunet.py                   FaceDetectorYN
      landmark.py                crop square + RGB/255 + D3 ONNX
      alignment.py               WFLW98 -> 5 diem + ArcFace template
      pipeline.py                gom cac buoc AI + quality/pose gate
      preview.py                 cua so OpenCV cua camera
    communication/
      mqtt_client.py             MQTTfy TLS
      esp32_uart.py              UART framed JSON, doc/ghi co gioi han
      image_uploader.py          HTTPS multipart + validate response
    services/
      recognition.py             loop camera, scan, quyen mo cua
      device_manager.py          xu ly command, ACK, sensor, state
      room_manager.py            snapshot gia tri cuc bo
    llm/tools.py                 local tools hop le cho LLM tuong lai
    llm/README.txt               chua tai model LLM
    audio/README.txt             chua cau hinh STT/TTS
    models/yunet.onnx            OpenCV Zoo YuNet user cung cap
    models/d3.onnx               User D3/V4.7 WFLW-98 + pose
    tools/demo_vision.py         test offline 1 anh - KHONG dieu khien cua
    tests/test_pipeline.py       test crop/preprocess/real ONNX/HTTPS
    tests/test_gateway.py        test ACK/MQTT/LLM-command/no IR
  esp32/smart_room/smart_room.ino all-in-one Arduino source
  docs/WEB_SERVER_CONTRACT.txt    HTTP + MQTT contract cho Web team

CAI DAT RASPBERRY PI (RASPBERRY PI OS 64-BIT)
----------------------------------------------
1. Cai Python 3.10+ , python3-venv, python3-pip; OpenCV can thu vien nen
   neu board con thieu: sudo apt install python3-opencv libgl1
2. cd raspberry
3. python3 -m venv --system-site-packages .venv
4. source .venv/bin/activate
5. python -m pip install -r requirements.txt
6. Sua .env: WEB_RECOGNITION_URL, WEB_DEVICE_TOKEN, MQTT_USERNAME/PASSWORD
   (neu MQTTfy yeu cau); kiem tra camera.
   MQTT_SENSOR_INTERVAL_SEC=10: ESP32 van gui UART moi 2.5s, Pi chi
   publish gia tri cam bien moi nhat moi 10s; bao chay doi thi gui ngay.
   KHONG co MQTT_STATE_INTERVAL_SEC: fan/light chi gui khi thay doi.
7. Bat UART tren Pi, tat serial login console:
   sudo raspi-config -> Interface Options -> Serial Port:
   login shell over serial? NO; serial hardware? YES.
   Kiem tra ls -l /dev/serial0 va pin 8/10 board cu the.
8. sudo usermod -aG dialout $USER (logout/login lai).
9. Dien day UART GPIO Pi <-> ESP32 (xem pin map ben duoi).
10. Nap esp32/smart_room/smart_room.ino qua Arduino IDE (board ESP32 DevKit),
    Arduino-ESP32 core 3.x; Library Manager: ArduinoJson v7, DHT sensor
    library (Adafruit), Adafruit Unified Sensor.
11. Test offline model truoc:
    python tools/demo_vision.py /path/to/face.jpg aligned.jpg
12. python -m unittest discover -s tests -p 'test_*.py' -v
13. python main.py (can ESP32/Camera/MQTT/Web endpoint thuc).

Luu y .env trong ZIP CHI la mau placeholder; se bao loi neu chua sua
WEB_RECOGNITION_URL va WEB_DEVICE_TOKEN.
KHONG dua .env da dien token vao GitHub/repo cong khai.

BAN DO CHAN ESP32 WROOM-32 DEVKIT - GIA DINH PHAN CUNG
-------------------------------------------------------
ESP32 GPIO16 RX2  <-- Pi GPIO14 TXD (header physical pin 8)
ESP32 GPIO17 TX2  --> Pi GPIO15 RXD (header physical pin 10)
ESP32 GND         --- Pi GND (pin 6)
UART 115200 baud, 3.3V. Moi board cap nguon on dinh phu hop.
KHONG NOI TIN HIEU 5V VAO CHAN PI/ESP32.

ESP32 GPIO21 -> DHT11/DHT22 DATA (code MAC DINH DHT11; phai doi type neu DHT22)
ESP32 GPIO22 <- Flame sensor DO (3.3V-safe; code mac dinh active LOW)
ESP32 GPIO23 -> Servo signal (cap nguon servo rieng 5V, GND chung)
ESP32 GPIO25 -> L9110S A-IA (PWM speed fan)
ESP32 GPIO26 -> L9110S A-IB (LOW direction)
ESP32 GPIO33 -> LED DC MOSFET driver gate/input (PWM)
ESP32 GPIO32 -> Active buzzer driver (MAC DINH TAT)
ESP32 GPIO18 <- IR1 ngoai cua (DO active LOW)
ESP32 GPIO19 <- IR2 trong cua (DO active LOW)

DHT11 module tuy loai can pull-up DATA phu hop.
Driver L9110S chi phu hop quat DC dong nho; KHONG DUNG cho quat 220V.
Quat, servo, den phai cap nguon rieng dung dien ap/dong; GND chung.
Flame module co the cap 5V, nhung tin hieu DO tren chan ESP32 PHAI <=3.3V.
Servo khoa 0 do, mo 90 do; dong neu hai IR =0 2s sau xac nhan
hoac qua 10s khong co luot. Pi dung app -> lock_door, watchdog du phong.
Chi dung mo hinh; hai IR KHONG du cam bien chong kep cua that.

D3 PREPROCESSING (DOC TU NOTEBOOK USER)
--------------------------------------
- Model ONNX input images [1,3,256,256] float32.
- BGR camera -> YUNET bbox (x,y,width,height).
- Tao square crop quanh tam bbox, width ceil(max(w,h)*1.25), black padding.
- Resize 256x256, BGR->RGB, /255, CHW, KHONG mean/std ImageNet.
- ONNX landmarks98 [1,98,2] normalized va pose_deg [1,3].
- Chuyen 98 toa do ve pixel anh goc qua size/left/top cua square crop.
- Lay 5 diem ArcFace: pupils 96/97 (hoac trung binh contours khi loi),
  nose tip 54, mouth corners 76/82, sort eyes/mouth theo x.
- estimateAffinePartial2D LMEDS, target ArcFace 112x112 expand_ratio=1.2
  giong processing.py cua Hugging Face cu; warpAffine tu anh goc BGR.
- Web server tu goi Hugging Face /extract_single crop_face=false.
- Tren Pi, yaw/pitch chi de loc chat luong, khong xoay 3D de align.

GIAO THUC / HIEU SUAT
---------------------
MQTT TLS broker.mqttfy.com:8883; KHONG co MQTT noi truc tiep ESP32.
HTTPS Post moi lan scan; mac dinh scan 3 giay / lan, cooldown 12 giay
sau khi mo cua; khong upload 30fps lien tuc. HTTPS chay tren daemon worker de camera OpenCV khong bi dung khi upload.
Neu can remote livestream WebRTC: sau khi Web team cung cap signaling
URI/ICE/TURN; module vision/preview.py hien chi la local OpenCV window.

IR da co FSM va JSON person_entered/person_exited dung theo contract backend.
Pi luu SQLite queue event de retry, xoa khi nhan occupancy/ack recorded.
Doc docs/IR_OCCUPANCY_IMPLEMENTATION_VI.md de xem luong/test.
KHONG su dung lam khoa cua that hoac he thong chong kep.

TEST DUOC / CHUA TEST
--------------------
[PASS] Python compile, 23 unittest offline.
[PASS] OpenCV YuNet ONNX phat hien mat demo; D3 ONNX forward; 112x112 align.
[PASS] HTTPS payload + response validation test fake endpoint.
[PASS] UART ACK -> MQTT reported state; change-only state, periodic sensor,
       reconnect snapshot, fire transitions va duplicate tests.
[CHUA] MQTT broker thật (chua co credential), real Web API/DB.
[CHUA] Arduino IDE compile/flash tren ESP32 that, GPIO/cam bien.
[CHUA] Camera / UART / latency tren Raspberry Pi that.

Dieu quan trong: Notebook dinh kem ten D3_Fixed_Eye nhung RUN_NAME ben
trong la "ablation_D2_no_closed_eye_e250". Da kiem tra contract ONNX,
CHUA co checkpoint de kiem chung ONNX tren voi thuc nghiem mang ten D3.

DO TIN CAY: Khi MQTT mat ket noi, command/result va alerts duoc giu
trong RAM toi da 256 event, gui lai khi ket noi. Mat dien Pi van co the
mat event chua gui; server can xu ly command_id/event_id de chong trung.
Pi khong ket noi database Web Server; chi luu SQLite queue retry occupancy.

MO CAMERA DEBUG TU CLI
---------------------
cd raspberry
python main.py --camera
Mo cua so OpenCV tren Raspberry Pi desktop; q/Esc de thoat.
Dung python main.py de chay khong can man hinh.
Da de san .env.example, khong dong goi .env co the chua token.

Debug doc lap khong can ket noi server/ESP: python tools/camera_debug.py (cua so OpenCV)
