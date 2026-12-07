import os
import sys
from django.apps import AppConfig


class IotConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.iot'
    label = 'iot'
    verbose_name = 'Quản lý Thiết bị IoT & Cảm biến'

    def ready(self):
        from django.conf import settings

        if not getattr(settings, 'MQTT_AUTO_START_IN_WEB', True):
            return

        # Không tự chạy MQTT thread khi chạy các lệnh quản trị (migrate, test, shell, run_mqtt_worker...)
        skip_cmds = {
            'makemigrations', 'migrate', 'collectstatic', 'test', 'shell',
            'createsuperuser', 'check', 'run_mqtt_worker', 'dbshell',
        }
        if any(cmd in sys.argv for cmd in skip_cmds):
            return

        # Nếu đang chạy `manage.py runserver` có autoreloader, chỉ chạy trên process con (RUN_MAIN=true)
        if 'runserver' in sys.argv and os.environ.get('RUN_MAIN') != 'true':
            return

        # Chỉ tự chạy khi có lệnh web server (runserver / daphne / gunicorn / uvicorn)
        is_web_proc = (
            'runserver' in sys.argv
            or any(srv in (sys.argv[0] or '').lower() for srv in ('daphne', 'gunicorn', 'uvicorn'))
        )
        if not is_web_proc:
            return

        from .mqtt_client import start_mqtt_background_thread
        start_mqtt_background_thread()
