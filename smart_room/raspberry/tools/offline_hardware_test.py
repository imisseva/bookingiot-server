"""Offline ESP32 hardware test; no MQTT, Web Server, or identity database.

Run from raspberry/:
    python tools/offline_hardware_test.py --port /dev/serial0

Commands: state | sensors | fan 0..100 | light 0..100 | door | help | quit

This intentionally sends the same line-delimited JSON UART protocol as the
production gateway. It automatically turns the fan and light off on exit.
"""
import argparse
import json
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from communication.esp32_uart import Esp32UART

PRINT_LOCK = threading.Lock()


def show(message):
    with PRINT_LOCK:
        print(message, flush=True)


def on_uart(packet):
    kind = packet.get('type')
    if kind == 'sensors':
        return
        show('[SENSOR] temperature_c={} valid={} fire_detected={}'.format(
            packet.get('temperature_c'), packet.get('temperature_valid'), packet.get('fire_detected')))
    elif kind == 'state':
        show('[STATE] fan={}% light={}%'.format(packet.get('fan'), packet.get('light')))
    elif kind == 'command_result':
        show('[ACK] id={} ok={} device={} value={} reason={}'.format(
            packet.get('id'), packet.get('ok'), packet.get('device'),
            packet.get('value'), packet.get('reason', 'none')))
    else:
        show('[UART] ' + json.dumps(packet, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description='Test ESP32 UART and sensors without a server')
    parser.add_argument('--port', default='/dev/serial0', help='Serial device, default /dev/serial0')
    parser.add_argument('--baud', type=int, default=115200)
    args = parser.parse_args()

    uart = Esp32UART(args.port, args.baud, on_uart)
    try:
        uart.start()
    except Exception as exc:
        raise SystemExit('Cannot open {}: {}. Check UART enable, wiring, port, and dialout permissions.'.format(args.port, exc))

    show('OFFLINE MODE: no MQTT, HTTP, or Web Server connection.')
    show('Commands: state | sensors | fan 0..100 | light 0..100 | door | help | quit')
    show('Sensor values are also printed automatically whenever ESP32 sends them.')
    try:
        while True:
            try:
                command = input('ESP32> ').strip().lower()
            except EOFError:
                break
            if not command:
                continue
            if command in ('quit', 'exit', 'q'):
                break
            if command == 'help':
                show('state | sensors | fan N | light N | door | quit  (N is 0..100)')
                continue
            if command in ('state', 'sensors'):
                uart.send('get_state' if command == 'state' else 'get_sensors', source='offline_test')
                continue
            if command == 'door':
                answer = input('Test model servo now? Confirm door path is clear [y/N]: ').strip().lower()
                if answer == 'y':
                    uart.send('open_door', source='offline_test')
                    show('Servo opens, then ESP32 firmware closes automatically after 5 seconds.')
                continue
            parts = command.split()
            if len(parts) == 2 and parts[0] in ('fan', 'light'):
                try:
                    value = int(parts[1])
                except ValueError:
                    show('Expected an integer percentage 0..100.')
                    continue
                if not 0 <= value <= 100:
                    show('Value must be 0..100.')
                    continue
                uart.send('set_fan' if parts[0] == 'fan' else 'set_light',
                          value=value, source='offline_test')
                continue
            show('Unknown command; type help.')
    except KeyboardInterrupt:
        show('\nInterrupted.')
    finally:
        # Keep the tabletop loads off when exiting a temporary test session.
        for kind in ('set_fan', 'set_light'):
            try:
                uart.send(kind, value=0, source='offline_test')
            except Exception as exc:
                show('WARNING: could not turn off {}: {}'.format(kind, exc))
        time.sleep(0.4)
        uart.close()
        show('Offline UART test finished. Fan/light off commands sent.')


if __name__ == '__main__':
    main()
