"""Target app: hệ thống "production" giả lập để ObservantAI giám sát.

Chạy (từ thư mục gốc project):
    .\\.venv\\Scripts\\python.exe -m uvicorn target_app.main:app --port 8001 --reload

Endpoint:
    GET  /health              còn sống không
    GET  /products            nghiệp vụ giả (bị ảnh hưởng bởi chaos)
    GET  /products/{id}       nghiệp vụ giả, id không tồn tại -> 404
    GET  /metrics             metrics Prometheus (chỉ metric của app, gọn cho LLM đọc)
    GET  /chaos               xem cấu hình sự cố hiện tại
    POST /chaos/latency       {"seconds": 2}   làm chậm /products
    POST /chaos/errors        {"rate": 0.5}    tỉ lệ lỗi 500 ở /products
    POST /chaos/reset         tắt mọi sự cố
"""

import asyncio
import json
import logging
import os
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Histogram, generate_latest
from pydantic import BaseModel, Field

SERVICE_NAME = "target-app"
LOG_PATH = Path(os.getenv("TARGET_LOG_PATH", "logs/target.log"))
SLOW_REQUEST_SECONDS = 1.0  # request chậm hơn ngưỡng này -> log level warning

# Không ghi log/metrics cho các đường dẫn "hạ tầng" để dữ liệu giám sát không bị nhiễu
UNTRACKED_PREFIXES = ("/metrics", "/chaos", "/docs", "/openapi.json", "/favicon.ico")


# ---------------------------------------------------------------------------
# Log JSON: mỗi dòng là 1 object JSON -> máy (và LLM) đọc được, lọc được
# ---------------------------------------------------------------------------
class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "service": SERVICE_NAME,
            "event": record.getMessage(),
        }
        entry.update(getattr(record, "fields", {}))
        return json.dumps(entry, ensure_ascii=False)


def build_logger() -> logging.Logger:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    log = logging.getLogger("target_app")
    log.setLevel(logging.INFO)
    log.propagate = False
    if not log.handlers:  # tránh gắn handler 2 lần khi --reload
        formatter = JsonFormatter()
        file_handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
        file_handler.setFormatter(formatter)
        console_handler = logging.StreamHandler(sys.stdout)  # để `docker compose logs` thấy
        console_handler.setFormatter(formatter)
        log.addHandler(file_handler)
        log.addHandler(console_handler)
    return log


logger = build_logger()

# ---------------------------------------------------------------------------
# Metrics: registry riêng -> /metrics chỉ có metric của app (ít token khi đưa cho LLM)
# ---------------------------------------------------------------------------
registry = CollectorRegistry()
REQUESTS = Counter(
    "target_requests_total",
    "Số request theo method, path và HTTP status",
    ["method", "path", "status"],
    registry=registry,
)
LATENCY = Histogram(
    "target_request_latency_seconds",
    "Độ trễ request theo path",
    ["path"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10),
    registry=registry,
)

# ---------------------------------------------------------------------------
# Chaos: trạng thái sự cố giả lập (lưu trong bộ nhớ, mất khi restart)
# ---------------------------------------------------------------------------
chaos_state = {"latency_seconds": 0.0, "error_rate": 0.0}


class LatencyChaos(BaseModel):
    seconds: float = Field(ge=0, le=10, description="Số giây làm chậm mỗi request /products")


class ErrorChaos(BaseModel):
    rate: float = Field(ge=0, le=1, description="Tỉ lệ request /products trả lỗi 500 (0..1)")


async def apply_chaos() -> None:
    """Dependency gắn vào các endpoint nghiệp vụ: chèn độ trễ và lỗi theo chaos_state."""
    if chaos_state["latency_seconds"] > 0:
        await asyncio.sleep(chaos_state["latency_seconds"])
    if random.random() < chaos_state["error_rate"]:
        logger.error(
            "request_failed",
            extra={"fields": {"error": "DatabaseError: connection pool exhausted"}},
        )
        raise HTTPException(status_code=500, detail="Internal Server Error")


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------
app = FastAPI(title="Target app (production giả lập)")

PRODUCTS = [
    {"id": 1, "name": "Bàn phím cơ", "price": 1_200_000},
    {"id": 2, "name": "Chuột không dây", "price": 450_000},
    {"id": 3, "name": "Màn hình 24 inch", "price": 3_500_000},
    {"id": 4, "name": "Tai nghe", "price": 800_000},
    {"id": 5, "name": "Webcam", "price": 650_000},
]


@app.middleware("http")
async def observe_requests(request: Request, call_next):
    """Đo thời gian, đếm metrics và ghi 1 dòng log JSON cho mỗi request."""
    if request.url.path.startswith(UNTRACKED_PREFIXES):
        return await call_next(request)

    start = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        elapsed = time.perf_counter() - start
        route = request.scope.get("route")
        # Dùng mẫu route (/products/{product_id}) thay vì URL thật để không sinh vô hạn nhãn
        path = route.path if route else "unmatched"
        REQUESTS.labels(request.method, path, str(status)).inc()
        LATENCY.labels(path).observe(elapsed)

        if status >= 500:
            level = logging.ERROR
        elif elapsed >= SLOW_REQUEST_SECONDS:
            level = logging.WARNING
        else:
            level = logging.INFO
        logger.log(
            level,
            "slow_request" if level == logging.WARNING else "request",
            extra={"fields": {
                "method": request.method,
                "path": request.url.path,
                "status": status,
                "latency_ms": round(elapsed * 1000, 1),
            }},
        )


@app.get("/health")
def health():
    return {"status": "ok", "service": SERVICE_NAME}


@app.get("/products", dependencies=[Depends(apply_chaos)])
def list_products():
    return PRODUCTS


@app.get("/products/{product_id}", dependencies=[Depends(apply_chaos)])
def get_product(product_id: int):
    for product in PRODUCTS:
        if product["id"] == product_id:
            return product
    raise HTTPException(status_code=404, detail="Product not found")


@app.get("/metrics")
def metrics():
    return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)


@app.get("/chaos")
def get_chaos():
    return chaos_state


@app.post("/chaos/latency")
def set_latency(body: LatencyChaos):
    chaos_state["latency_seconds"] = body.seconds
    return chaos_state


@app.post("/chaos/errors")
def set_errors(body: ErrorChaos):
    chaos_state["error_rate"] = body.rate
    return chaos_state


@app.post("/chaos/reset")
def reset_chaos():
    chaos_state["latency_seconds"] = 0.0
    chaos_state["error_rate"] = 0.0
    return chaos_state
