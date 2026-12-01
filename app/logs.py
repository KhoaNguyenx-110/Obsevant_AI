"""Log JSON có cấu trúc cho ObservantAI.

Quy tắc: KHÔNG ghi nội dung câu hỏi/câu trả lời, prompt, API key. Chỉ ghi số liệu vận hành
(event, status, steps, token, latency, mã lỗi) -> đủ để giám sát mà không lộ dữ liệu.
"""

import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

from app.config import settings

SERVICE_NAME = "observant-ai"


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
    log_path = Path(settings.agent_log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log = logging.getLogger("observant_ai")
    log.setLevel(logging.INFO)
    log.propagate = False
    if not log.handlers:  # tránh gắn handler 2 lần khi --reload
        formatter = JsonFormatter()
        file_handler = logging.FileHandler(log_path, encoding="utf-8")
        file_handler.setFormatter(formatter)
        console_handler = logging.StreamHandler(sys.stdout)  # để `docker compose logs` thấy
        console_handler.setFormatter(formatter)
        log.addHandler(file_handler)
        log.addHandler(console_handler)
    return log


logger = build_logger()


def log_event(event: str, level: int = logging.INFO, **fields) -> None:
    """Ghi 1 dòng JSON: log_event("chat_completed", steps=2, latency_ms=4500)."""
    logger.log(level, event, extra={"fields": fields})
