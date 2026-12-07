"""
Django settings for spacebook IoT Smart Meeting Room project.
"""

from pathlib import Path
import os
from dotenv import load_dotenv
import dj_database_url

BASE_DIR = Path(__file__).resolve().parent.parent

# Load environment variables from .env
load_dotenv(BASE_DIR / '.env')

SECRET_KEY = os.getenv('SECRET_KEY', 'django-insecure-(br^ao3kys2iqjxm3b1qzx1s*7lg$ift5-27++f+h)nx&avc84')

DEBUG = os.getenv('DEBUG', 'True') == 'True'

ALLOWED_HOSTS = ['*']

SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
_extra_csrf_origins = [o.strip() for o in os.getenv('CSRF_TRUSTED_ORIGINS', '').split(',') if o.strip()]
CSRF_TRUSTED_ORIGINS = [
    'https://*.up.railway.app',
    'https://*.ngrok-free.app',
    'https://*.ngrok-free.dev',
    'https://*.ngrok.io',
    'https://*.trycloudflare.com',
    *_extra_csrf_origins,
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]

# Application definition - Daphne must be first in INSTALLED_APPS for Channels
INSTALLED_APPS = [
    'daphne',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',

    # Channels & Websockets
    'channels',

    # Custom SpaceBook IoT Apps
    'apps.accounts',
    'apps.halls',
    'apps.equipments',
    'apps.bookings',
    'apps.notifications',
    'apps.iot',
    'apps.ai_agent',
]

ASGI_APPLICATION = 'spacebook.asgi.application'

# Redis & Channel Layer Configuration
USE_REDIS = os.getenv('USE_REDIS', 'False').lower() in ('true', '1', 'yes')
REDIS_URL = os.getenv('REDIS_URL', 'redis://127.0.0.1:6379/0')

if USE_REDIS:
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            "CONFIG": {
                "hosts": [{
                    "address": REDIS_URL,
                    "socket_timeout": 60,
                    "socket_connect_timeout": 10,
                }],
            },
        },
    }
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
            "KEY_PREFIX": "spacebook",
        }
    }
    SESSION_ENGINE = "django.contrib.sessions.backends.cached_db"
else:
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels.layers.InMemoryChannelLayer"
        }
    }
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        }
    }

# Celery Configuration
CELERY_BROKER_URL = os.getenv('CELERY_BROKER_URL', REDIS_URL)
CELERY_RESULT_BACKEND = os.getenv('CELERY_RESULT_BACKEND', REDIS_URL)
CELERY_ACCEPT_CONTENT = ['json']
CELERY_TASK_SERIALIZER = 'json'
CELERY_RESULT_SERIALIZER = 'json'
CELERY_TIMEZONE = 'Asia/Ho_Chi_Minh'
CELERY_TASK_ALWAYS_EAGER = not USE_REDIS

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'spacebook.middleware.SimpleCorsMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]
import os

if DEBUG and os.getenv("DISABLE_CSRF_FOR_DEV") == "1":
    MIDDLEWARE.remove(
        'django.middleware.csrf.CsrfViewMiddleware'
    )
ROOT_URLCONF = 'spacebook.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'spacebook.context_processors.iot_endpoints_context',
            ],
        },
    },
]

WSGI_APPLICATION = 'spacebook.wsgi.application'

# Database Configuration (PostgreSQL via DATABASE_URL or SQLite fallback)
DATABASE_URL = os.getenv('DATABASE_URL', '').strip()
if DATABASE_URL:
    DATABASES = {
        'default': dj_database_url.parse(
            DATABASE_URL,
            conn_max_age=int(os.getenv('DB_CONN_MAX_AGE', '600')),
            conn_health_checks=True,
        )
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }

AUTH_USER_MODEL = 'accounts.Account'

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
        'OPTIONS': {
            'min_length': 4,
        }
    },
]

LANGUAGE_CODE = 'vi'

TIME_ZONE = 'Asia/Ho_Chi_Minh'

USE_I18N = True

USE_TZ = True

STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = [
    BASE_DIR / 'static',
]

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'dashboard'
LOGOUT_REDIRECT_URL = 'login'

# Email Configuration
EMAIL_BACKEND = os.getenv('DJANGO_EMAIL_BACKEND', 'django.core.mail.backends.console.EmailBackend')
EMAIL_HOST = os.getenv('EMAIL_HOST', 'smtp.gmail.com')
EMAIL_PORT = int(os.getenv('EMAIL_PORT', 587))
EMAIL_USE_TLS = os.getenv('EMAIL_USE_TLS', 'True') == 'True'
EMAIL_HOST_USER = os.getenv('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.getenv('EMAIL_HOST_PASSWORD', '')
DEFAULT_FROM_EMAIL = os.getenv('DEFAULT_FROM_EMAIL', 'SpaceBook IoT <no-reply@spacebook.vn>')
EMAIL_SUBJECT_PREFIX = '[SpaceBook IoT] '

# Hugging Face Face Recognition Settings (1 endpoint duy nhất xử lý 1-5 ảnh)
FACE_EMBEDDING_URL = os.getenv('FACE_EMBEDDING_URL', 'https://ghuy0112-posedetection.hf.space/extract_profile')
FACE_COSINE_THRESHOLD = float(os.getenv('FACE_COSINE_THRESHOLD', '0.45'))
FACE_COSINE_MARGIN = float(os.getenv('FACE_COSINE_MARGIN', '0.05'))
FACE_DUPLICATE_THRESHOLD = float(os.getenv('FACE_DUPLICATE_THRESHOLD', '0.65'))
FACE_API_TIMEOUT = int(os.getenv('FACE_API_TIMEOUT', '15'))

# IoT Automation Default Settings
IOT_EMPTY_ROOM_TIMEOUT_MINUTES = int(os.getenv('IOT_EMPTY_ROOM_TIMEOUT_MINUTES', '5'))
IOT_COMMAND_TIMEOUT_SECONDS = int(os.getenv('IOT_COMMAND_TIMEOUT_SECONDS', '5'))
IOT_COMMAND_EXPIRE_SECONDS = int(os.getenv('IOT_COMMAND_EXPIRE_SECONDS', '60'))
IOT_SENSOR_DB_SAVE_INTERVAL_SECONDS = int(os.getenv('IOT_SENSOR_DB_SAVE_INTERVAL_SECONDS', '60'))
IOT_VOICE_OVERRIDE_MINUTES = int(os.getenv('IOT_VOICE_OVERRIDE_MINUTES', '10'))

# MQTT Broker Configuration (MQTTY / TLS)
MQTT_BROKER_HOST = os.getenv('MQTT_BROKER_HOST', 'broker.mqtty.com')
MQTT_BROKER_PORT = int(os.getenv('MQTT_BROKER_PORT', '8883'))
MQTT_USE_TLS = os.getenv('MQTT_USE_TLS', 'True').lower() in ('true', '1', 'yes')
MQTT_USERNAME = os.getenv('MQTT_USERNAME', '')
MQTT_PASSWORD = os.getenv('MQTT_PASSWORD', '')
MQTT_CLIENT_ID_PREFIX = os.getenv('MQTT_CLIENT_ID_PREFIX', 'spacebook-backend')
MQTT_AUTO_START_IN_WEB = os.getenv('MQTT_AUTO_START_IN_WEB', 'True').lower() in ('true', '1', 'yes')

# Supabase Storage Configuration
SUPABASE_URL = os.getenv('SUPABASE_URL', '').rstrip('/')
SUPABASE_SECRET_KEY = os.getenv('SUPABASE_SECRET_KEY', '')
SUPABASE_STORAGE_BUCKET_1 = os.getenv('SUPABASE_STORAGE_BUCKET_1', 'anh_nhan_vien')
SUPABASE_STORAGE_BUCKET_2 = os.getenv('SUPABASE_STORAGE_BUCKET_2', 'anh_nguoi_la')

# Cấu hình tách riêng Container Web (8000) và Container API/WebSocket (8001)
SPLIT_SERVICES = os.getenv('SPLIT_SERVICES', 'False').lower() in ('true', '1', 'yes')
API_WS_PORT = os.getenv('API_WS_PORT', '8001')
