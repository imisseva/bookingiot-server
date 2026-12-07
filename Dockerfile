FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

# Cài đặt các thư viện hệ thống tối thiểu (PostgreSQL + OpenCV/MediaPipe)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev \
    gcc \
    libgl1 \
    libegl1 \
    libgles2 \
    libglib2.0-0 \
    libxcb1 \
    libsm6 \
    libxext6 \
    libxrender1 \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Cài đặt các gói Python
COPY requirements.txt /app/
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# Sao chép toàn bộ mã nguồn dự án
COPY . /app/

# Đảm bảo các thư mục lưu trữ tồn tại
RUN mkdir -p /app/media/access_snapshots /app/static /app/staticfiles

EXPOSE 8000 8001

CMD ["python", "docker_entrypoint.py"]
