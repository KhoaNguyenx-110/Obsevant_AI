# Image cho ObservantAI (agent). Build từ thư mục gốc project:
#   docker build -f app/Dockerfile -t observant-agent .
FROM python:3.14-slim

# Không sinh .pyc; in log ra ngay (không đệm) để `docker compose logs` thấy liền
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Cài thư viện TRƯỚC khi copy code: đổi code không làm mất cache của bước cài đặt
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ app/

# Chạy bằng user thường, không dùng root. /app/logs: log của chính agent
RUN useradd --create-home appuser && mkdir -p /app/logs && chown appuser:appuser /app/logs
USER appuser

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
