# Smart Room USB update

## Raspberry Pi
Run `python main.py` in `raspberry/` with the existing `.env` and dependencies. USB ports are detected automatically from `/dev/serial/by-id`, `/dev/ttyUSB*`, `/dev/ttyACM*`. Do not run another serial monitor simultaneously. USB permission: add user to `dialout` group if required.

## ESP32
Flash `esp32/smart_room/smart_room.ino` with Arduino-ESP32 3.x, ArduinoJson 7, Adafruit DHT and Unified Sensor. USB UART Serial at 115200. GPIO map and fan PWM are preserved from the provided firmware.

## Important server integration
Existing Web contract DOES NOT define a desired-state read-back topic. To restore levels after ESP32 reboot, Web MUST publish the authoritative desired state to `room/01/devices/desired` (retained or on request), with payload `{"room_id":"room-01","devices":{"fan":{"level":60},"light":{"level":80}}}`. Pi publishes `room/01/devices/desired/request` when ESP32 boots. Until Web implements this, automatic restoration CANNOT be guaranteed. The Pi intentionally avoids treating boot-zero PWM as desired.

## Notes
- USB disconnection causes reconnect, not forced hardware reset. Firmware supports `restart` command, but does not automatically reset on missing heartbeat. A hardware reset of a fully frozen ESP32 needs extra hardware or a watchdog.
- Door entry timeout 15s is applied while waiting for IR1; no timeout added to other stages to preserve sample sequence. IR clear postpones closing, but IR sensors are not a certified anti-pinch system.
- ESP32 RAM peopleCount resets to 0 on reboot. Backend occupancy event count remains independent; synchronizing a new baseline requires an explicit server protocol and is not implemented.
- Face size 24% frame width; two consecutive eligible scan attempts (3-second scan period by default), wait for HTTP response, 3-second denied cooldown.
- Original ZIP contains sensitive `.env` credentials; handle the resulting archive privately.
