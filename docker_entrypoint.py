import os
import sys
import time
import subprocess
import socket
from urllib.parse import urlparse


def wait_for_port(host, port, service_name, timeout=45):
    print(f"[Docker Entrypoint] Đang chờ dịch vụ {service_name} ({host}:{port})...")
    start_time = time.time()
    while time.time() - start_time < timeout:
        try:
            with socket.create_connection((host, port), timeout=2):
                print(f"[Docker Entrypoint] Dịch vụ {service_name} ({host}:{port}) đã sẵn sàng!")
                return True
        except OSError:
            time.sleep(1)
    print(f"[Docker Entrypoint] Cảnh báo: Quá thời gian chờ {service_name}, tiếp tục khởi chạy...")
    return False


def main():
    db_url = os.getenv('DATABASE_URL', '')
    if db_url:
        parsed = urlparse(db_url)
        if parsed.hostname:
            wait_for_port(parsed.hostname, parsed.port or 5432, "PostgreSQL")

    redis_url = os.getenv('REDIS_URL', '')
    if os.getenv('USE_REDIS', '').lower() in ('true', '1', 'yes') and redis_url:
        parsed_r = urlparse(redis_url)
        if parsed_r.hostname:
            wait_for_port(parsed_r.hostname, parsed_r.port or 6379, "Redis")

    role = os.getenv('CONTAINER_ROLE', 'web')

    if role == 'web':
        print("[Container WEB - Cổng 8000] Đang chạy migrate cơ sở dữ liệu...")
        subprocess.run([sys.executable, "manage.py", "migrate", "--noinput"], check=True)

        if os.getenv('RUN_SEED_DATA', 'False').lower() in ('true', '1', 'yes'):
            print("[Container WEB - Cổng 8000] Đang khởi tạo tài khoản quản trị mặc định...")
            subprocess.run([sys.executable, "manage.py", "seed_data"], check=True)

        print("[Container WEB - Cổng 8000] Đang gom file tĩnh (collectstatic)...")
        subprocess.run([sys.executable, "manage.py", "collectstatic", "--noinput"], check=True)

        port = os.getenv('PORT', '8000')
        split_services = os.getenv('SPLIT_SERVICES', 'False').lower() in ('true', '1', 'yes')

        if split_services:
            print(f"[Container WEB - Cổng {port}] Khởi động Web UI Server (Gunicorn WSGI) tại 0.0.0.0:{port}...")
            gunicorn_cmd = [
                "gunicorn",
                "spacebook.wsgi:application",
                "--bind", f"0.0.0.0:{port}",
                "--workers", "2",
                "--threads", "3",
            ]
            if os.getenv('GUNICORN_RELOAD', 'False').lower() in ('true', '1'):
                gunicorn_cmd.append("--reload")
            os.execvp("gunicorn", gunicorn_cmd)
        else:
            print(f"[Container WEB (Single/ASGI) - Cổng {port}] Khởi động Daphne ASGI Server (Web + API + WebSocket) tại 0.0.0.0:{port}...")
            os.execvp("daphne", ["daphne", "-b", "0.0.0.0", "-p", port, "spacebook.asgi:application"])

    elif role == 'api_ws':
        # Chờ một chút để container web chạy xong migrate lần đầu
        time.sleep(3)
        print("[Container API & WEBSOCKET - Cổng 8001] Khởi động ASGI Daphne Server tại 0.0.0.0:8001...")
        os.execvp("daphne", ["daphne", "-b", "0.0.0.0", "-p", "8001", "spacebook.asgi:application"])

    elif role == 'celery':
        time.sleep(3)
        print("[Container CELERY] Khởi động Celery Worker...")
        os.execvp("celery", ["celery", "-A", "spacebook", "worker", "-l", "info"])

    elif role == 'mqtt_worker':
        time.sleep(3)
        print("[Container MQTT WORKER] Khởi động MQTT Worker kết nối MQTTY Broker...")
        os.execvp(sys.executable, [sys.executable, "manage.py", "run_mqtt_worker"])

    else:
        if len(sys.argv) > 1:
            os.execvp(sys.argv[1], sys.argv[1:])


if __name__ == '__main__':
    main()
