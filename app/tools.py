"""Tool của ObservantAI: CHỈ ĐỌC, có allowlist cứng.

LLM không tự chạy được gì. Nó chỉ ĐỀ XUẤT tên tool + arguments (JSON);
backend kiểm tra tên trong allowlist, kiểm tra arguments, rồi mới chạy.

Nguyên tắc output: GỌN. Context của model chỉ 4096 token, nên tool phải tóm tắt
thay vì trả dữ liệu thô.
"""

import json
import time
from collections import Counter, defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from prometheus_client.parser import text_string_to_metric_families
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from app.config import settings

TOOL_HTTP_TIMEOUT_SECONDS = 5.0  # tool không được treo lâu hơn mức này
MAX_LOG_LINES = 30  # trần cứng số dòng log trả cho LLM
LOG_WINDOW = 200  # chỉ đọc 200 dòng log cuối (lọc theo thời gian cũng nằm trong 200 dòng này)
MAX_WINDOW_MINUTES = 60  # trần của tham số minutes
SLOW_BUCKET_SECONDS = 1.0  # request > 1s tính là chậm (khớp ngưỡng slow_request của target app)


class UnknownToolError(Exception):
    """LLM đòi gọi tool không có trong allowlist -> HTTP 422 unknown_tool."""


class StrictArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")  # không nhận tham số lạ (vd model tự bịa "url")


async def http_get(path: str) -> httpx.Response:
    async with httpx.AsyncClient(timeout=TOOL_HTTP_TIMEOUT_SECONDS) as client:
        return await client.get(f"{settings.target_url}{path}")


# ---------------------------------------------------------------------------
# Tool 1: check_health
# ---------------------------------------------------------------------------
class CheckHealthArgs(StrictArgs):
    pass


async def check_health(args: CheckHealthArgs) -> dict:
    """Gọi GET /health của target app, trả về trạng thái + độ trễ."""
    start = time.perf_counter()
    try:
        response = await http_get("/health")
    except httpx.HTTPError as exc:
        # Target sập KHÔNG phải lỗi của agent: trả kết quả cho LLM để nó báo lại cho người dùng
        return {"reachable": False, "error": type(exc).__name__}
    return {
        "reachable": True,
        "status_code": response.status_code,
        "latency_ms": round((time.perf_counter() - start) * 1000, 1),
    }


# ---------------------------------------------------------------------------
# Tool 2: get_metrics — đọc /metrics và TÓM TẮT theo path
# ---------------------------------------------------------------------------
class GetMetricsArgs(StrictArgs):
    path: str | None = None  # lọc 1 path, vd "/products"; None = tất cả


async def get_metrics(args: GetMetricsArgs) -> dict:
    try:
        response = await http_get("/metrics")
    except httpx.HTTPError as exc:
        return {"reachable": False, "error": type(exc).__name__}

    raw: dict = defaultdict(lambda: {"statuses": Counter(), "lat_sum": 0.0, "lat_count": 0.0, "fast": 0.0})
    for family in text_string_to_metric_families(response.text):
        for s in family.samples:
            path = s.labels.get("path")
            if path is None:
                continue
            item = raw[path]
            if s.name == "target_requests_total":
                item["statuses"][s.labels["status"]] += s.value
            elif s.name == "target_request_latency_seconds_sum":
                item["lat_sum"] = s.value
            elif s.name == "target_request_latency_seconds_count":
                item["lat_count"] = s.value
            elif s.name == "target_request_latency_seconds_bucket" and float(s.labels["le"]) == SLOW_BUCKET_SECONDS:
                item["fast"] = s.value  # số request <= 1s

    summary = {}
    for path, item in raw.items():
        if args.path and path != args.path:
            continue
        total = int(sum(item["statuses"].values()))
        errors_5xx = int(sum(v for k, v in item["statuses"].items() if k.startswith("5")))
        summary[path] = {
            "requests": total,
            "by_status": {k: int(v) for k, v in sorted(item["statuses"].items())},
            "error_rate_5xx_percent": round(errors_5xx / total * 100, 1) if total else 0.0,
            "avg_latency_ms": round(item["lat_sum"] / item["lat_count"] * 1000, 1) if item["lat_count"] else 0.0,
            "slow_requests_over_1s": int(item["lat_count"] - item["fast"]),
        }
    return {
        "reachable": True,
        "note": "Số liệu cộng dồn từ lúc target app khởi động (không phải chỉ vài phút gần đây).",
        "paths": summary,
    }


# ---------------------------------------------------------------------------
# Tool 3: get_recent_logs — đọc N dòng log JSON cuối, viết gọn
# ---------------------------------------------------------------------------
class GetRecentLogsArgs(StrictArgs):
    lines: int = 10
    level: str | None = None  # "info" | "warning" | "error"
    minutes: int | None = None  # chỉ xét log trong N phút gần nhất; None = cả 200 dòng cuối

    @field_validator("lines")
    @classmethod
    def clamp_lines(cls, v: int) -> int:
        # Kẹp thay vì báo lỗi: model nhỏ hay xin 100 dòng; báo lỗi sẽ tốn thêm 1 lượt LLM
        return max(1, min(v, MAX_LOG_LINES))

    @field_validator("minutes")
    @classmethod
    def clamp_minutes(cls, v: int | None) -> int | None:
        return None if v is None else max(1, min(v, MAX_WINDOW_MINUTES))

    @field_validator("level")
    @classmethod
    def check_level(cls, v: str | None) -> str | None:
        if v is None or v.strip() == "":
            return None
        v = v.strip().lower()
        if v not in {"info", "warning", "error"}:
            raise ValueError("level phải là info, warning hoặc error")
        return v


def compact(entry: dict) -> str:
    """{"ts":..., "level":"error", "event":..., ...} -> '04:08:46 error request_failed error=...'"""
    hhmmss = str(entry.get("ts", ""))[11:19]
    extras = " ".join(f"{k}={v}" for k, v in entry.items() if k not in {"ts", "level", "event", "service"})
    return f"{hhmmss} {entry.get('level', '?')} {entry.get('event', '?')} {extras}".strip()


def parse_ts(entry: dict) -> datetime | None:
    """'2026-12-02T02:57:39.177+00:00' -> datetime có múi giờ; dòng thiếu/sai ts -> None."""
    try:
        ts = datetime.fromisoformat(str(entry.get("ts", "")))
    except ValueError:
        return None
    return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)


def time_range(items: list[dict]) -> str | None:
    """Khoảng thời gian (giờ UTC) của các dòng log, vd '02:57:30-02:57:39'. Log ghi theo thứ tự thời gian."""
    if not items:
        return None
    first, last = str(items[0].get("ts", ""))[11:19], str(items[-1].get("ts", ""))[11:19]
    return first if first == last else f"{first}-{last}"


def is_slow(entry: dict) -> bool:
    """Request chậm >1s. Request 5xx chậm được target ghi là event 'request' level error, nên phải xét cả latency_ms."""
    return entry.get("event") == "slow_request" or float(entry.get("latency_ms", 0)) >= SLOW_BUCKET_SECONDS * 1000


def count_errors_during_slow(errors: list[dict], slow: list[dict]) -> int:
    """Đếm lỗi 5xx xảy ra TRONG LÚC một request chậm đang chạy.

    Log được ghi lúc request KẾT THÚC, nên request chậm chạy trong [ts - latency_ms, ts].
    Xét từng request chậm riêng (không gộp thành 1 khoảng lớn): 2 đợt chậm cách xa nhau
    không làm đợt lỗi nằm giữa bị tính là "cùng lúc".
    Request vừa lỗi vừa chậm tự nằm trong khoảng của chính nó -> được tính.
    Bằng 0 -> lỗi và chậm KHÔNG xảy ra cùng lúc -> log không có bằng chứng lỗi gây ra chậm.
    """
    intervals = [(ts - timedelta(milliseconds=float(e.get("latency_ms", 0))), ts)
                 for e in slow if (ts := parse_ts(e))]
    return sum(
        1 for e in errors
        if (ts := parse_ts(e)) and any(start <= ts <= end for start, end in intervals)
    )


def slow_cause_hint(slow_count: int, error_count: int, errors_during_slow: int) -> str | None:
    """Kết luận do CODE rút ra (luật cố định), để model nhỏ không tự suy diễn sai tương quan thành nguyên nhân."""
    if slow_count == 0:
        return None
    if errors_during_slow > 0:
        return f"Có {errors_during_slow} lỗi 5xx xảy ra trong lúc request chậm: lỗi và chậm xảy ra cùng lúc."
    if error_count > 0:
        return ("Không có lỗi 5xx nào xảy ra trong lúc request chậm: log KHÔNG cho thấy lỗi gây ra chậm. "
                "Lỗi 5xx là sự cố riêng, xảy ra vào lúc khác.")
    return "Không có lỗi 5xx: log không ghi nguyên nhân gây chậm."


async def get_recent_logs(args: GetRecentLogsArgs) -> dict:
    log_path = Path(settings.target_log_path)
    if not log_path.exists():
        return {"available": False, "error": "Không tìm thấy file log", "path": str(log_path)}

    with log_path.open(encoding="utf-8") as f:
        window = deque(f, maxlen=LOG_WINDOW)  # chỉ giữ 200 dòng cuối, không đọc cả file vào RAM

    entries = []
    for line in window:
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue  # bỏ qua dòng hỏng

    now = datetime.now(timezone.utc)
    if args.minutes is not None:
        # Lọc theo thời gian: sự cố cũ không lẫn vào chẩn đoán hiện tại
        since = now - timedelta(minutes=args.minutes)
        entries = [e for e in entries if (ts := parse_ts(e)) and ts >= since]

    # Tóm tắt từ log: khác get_metrics (cộng dồn từ lúc khởi động)
    requests = [e for e in entries if e.get("event") in {"request", "slow_request"}]
    errors = [e for e in requests if int(e.get("status", 0)) >= 500]
    slow = [e for e in requests if is_slow(e)]
    error_messages = Counter(e["error"] for e in entries if e.get("event") == "request_failed" and "error" in e)
    errors_during_slow = count_errors_during_slow(errors, slow)
    summary = {
        "requests": len(requests),
        "errors_5xx": len(errors),
        "errors_time": time_range(errors),
        "top_errors": dict(error_messages.most_common(3)),
        "slow_requests_over_1s": len(slow),
        "slow_time": time_range(slow),
        "slow_by_status": dict(Counter(str(e.get("status", "?")) for e in slow)),
        "errors_5xx_during_slow_requests": errors_during_slow,
        "slow_cause_hint": slow_cause_hint(len(slow), len(errors), errors_during_slow),
        "level_counts": dict(Counter(e.get("level", "?") for e in entries)),
    }

    matched = [e for e in entries if args.level is None or e.get("level") == args.level]
    selected = matched[-args.lines:]
    return {
        "available": True,
        "now_utc": now.strftime("%H:%M:%S"),  # mọi giờ trong output đều là UTC
        "window": f"{args.minutes} phút gần nhất" if args.minutes else f"{LOG_WINDOW} dòng log cuối",
        "summary": summary,
        "filter_level": args.level,
        "returned": len(selected),
        "lines": [compact(e) for e in selected],
    }


# ---------------------------------------------------------------------------
# Allowlist: tên tool -> (model kiểm tra arguments, hàm thực thi)
# ---------------------------------------------------------------------------
TOOL_REGISTRY = {
    "check_health": (CheckHealthArgs, check_health),
    "get_metrics": (GetMetricsArgs, get_metrics),
    "get_recent_logs": (GetRecentLogsArgs, get_recent_logs),
}

# Schema gửi cho LLM (chuẩn Chat Completions): mô tả rõ để model biết KHI NÀO nên gọi
TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "check_health",
            "description": "Kiểm tra target app còn sống không: reachable, status_code, latency_ms.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_metrics",
            "description": (
                "Tóm tắt metrics của target app theo từng path: số request, số request theo HTTP status, "
                "tỉ lệ lỗi 5xx (%), độ trễ trung bình (ms), số request chậm hơn 1 giây. "
                "Dùng khi hỏi về lỗi, tỉ lệ lỗi, độ trễ, hệ thống chậm, lưu lượng."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Chỉ lấy 1 path, vd /products. Bỏ trống = tất cả."},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_recent_logs",
            "description": (
                "Đọc log gần đây của target app: tóm tắt (số request, lỗi 5xx và thời điểm, request chậm >1s "
                "và thời điểm, số lỗi xảy ra trong lúc đang chậm, thông báo lỗi hay gặp nhất) + các dòng log cuối. "
                "Dùng để tìm NGUYÊN NHÂN lỗi hoặc chậm."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "lines": {"type": "integer", "description": "Số dòng, mặc định 10, tối đa 30."},
                    "minutes": {
                        "type": "integer",
                        "description": "Chỉ xét log trong N phút gần nhất (1-60). Dùng 10 khi chẩn đoán sự cố hiện tại.",
                    },
                    "level": {
                        "type": "string",
                        "enum": ["info", "warning", "error"],
                        "description": "Chỉ lấy log có level này. Bỏ trống = mọi level.",
                    },
                },
                "required": [],
            },
        },
    },
]


async def execute_tool(name: str, arguments: str) -> str:
    """Kiểm tra allowlist + arguments rồi chạy tool. Luôn trả về chuỗi JSON để gửi lại cho LLM."""
    if name not in TOOL_REGISTRY:
        raise UnknownToolError(name)

    args_model, func = TOOL_REGISTRY[name]
    try:
        raw = json.loads(arguments) if arguments.strip() else {}
        args = args_model.model_validate(raw)
    except (json.JSONDecodeError, ValidationError) as exc:
        # Arguments sai: báo lại cho LLM để nó tự sửa ở lượt sau (không làm sập request)
        return json.dumps({"error": "invalid_arguments", "detail": str(exc)[:300]}, ensure_ascii=False)

    result = await func(args)
    return json.dumps(result, ensure_ascii=False)
