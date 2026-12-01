# Image cho target app ("production" giả lập). Build từ thư mục gốc project:
#   docker build -f target_app/Dockerfile -t observant-target .
FROM python:3.14-slim

# Không sinh .pyc; in log ra ngay (không đệm) để `docker compose logs` thấy liền
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Cài thư viện TRƯỚC khi copy code: đổi code không làm mất cache của bước cài đặt
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY target_app/ target_app/

# Chạy bằng user thường, không dùng root. Tạo sẵn thư mục log thuộc user này
# (volume rỗng sẽ nhận quyền sở hữu từ thư mục này -> app ghi được log)
RUN useradd --create-home appuser && mkdir -p /app/logs && chown appuser:appuser /app/logs
USER appuser

EXPOSE 8001
CMD ["uvicorn", "target_app.main:app", "--host", "0.0.0.0", "--port", "8001"]
