"""Cấu hình ObservantAI, đọc 1 lần từ biến môi trường / file .env lúc import.

Đổi .env xong phải khởi động lại uvicorn thì mới có hiệu lực.
"""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()  # biến môi trường có sẵn (vd do Docker Compose đặt) được ưu tiên hơn .env


@dataclass(frozen=True)  # frozen: không ai sửa được cấu hình khi app đang chạy
class Settings:
    llm_base_url: str
    llm_model: str
    llm_api_key: str
    llm_timeout_seconds: float
    llm_max_retries: int  # số lần SDK tự gửi lại khi lỗi mạng/timeout/5xx
    max_steps: int
    target_url: str  # địa chỉ hệ thống bị giám sát (target app)
    target_log_path: str  # file log JSON của target app (agent chỉ ĐỌC)
    agent_log_path: str  # file log JSON của chính ObservantAI


def load_settings() -> Settings:
    return Settings(
        llm_base_url=os.getenv("LLM_BASE_URL", "http://127.0.0.1:11434/v1"),
        llm_model=os.getenv("LLM_MODEL", "qwen3:4b-instruct"),
        llm_api_key=os.getenv("LLM_API_KEY", "ollama"),
        llm_timeout_seconds=float(os.getenv("LLM_TIMEOUT_SECONDS", "60")),
        llm_max_retries=int(os.getenv("LLM_MAX_RETRIES", "1")),
        max_steps=int(os.getenv("MAX_STEPS", "4")),
        target_url=os.getenv("TARGET_URL", "http://127.0.0.1:8001").rstrip("/"),
        target_log_path=os.getenv("TARGET_LOG_PATH", "logs/target.log"),
        agent_log_path=os.getenv("AGENT_LOG_PATH", "logs/agent.log"),
    )


settings = load_settings()
