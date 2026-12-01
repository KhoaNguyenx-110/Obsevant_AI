"""ObservantAI: agent giám sát hệ thống. Bước 6: xử lý lỗi rõ ràng + log JSON.

Chạy (từ thư mục gốc project, target app chạy sẵn ở cổng 8001):
    .\\.venv\\Scripts\\python.exe -m uvicorn app.main:app --port 8000 --reload

Bảng lỗi của POST /chat (detail.code):
    422 validation_error   body JSON sai
    422 unknown_tool       LLM đòi gọi tool ngoài allowlist
    409 max_steps_exceeded vượt MAX_STEPS lượt gọi LLM
    504 llm_timeout        LLM không trả lời kịp
    503 llm_unreachable    không kết nối được LLM
    502 llm_api_error      LLM/provider trả lỗi (vd sai tên model)
    500 internal_error     lỗi không lường trước
"""

import logging
import time
import uuid

import openai
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, Field

from app import metrics
from app.agent import AgentResult, MaxStepsExceededError, run_agent
from app.config import settings
from app.logs import log_event
from app.tools import UnknownToolError

app = FastAPI(title="ObservantAI", version="0.8.0")


class ChatInput(BaseModel):
    # min_length=1: chuỗi rỗng -> 422; max_length: chặn prompt quá dài (context chỉ 4096 token)
    message: str = Field(min_length=1, max_length=2000, examples=["Vì sao hệ thống bị lỗi?"])


class ChatOutput(BaseModel):
    request_id: str  # dùng để tìm dòng log tương ứng
    answer: str
    steps: int  # số lượt gọi LLM (1 step = 1 lượt)
    tools_executed: int  # số tool backend đã thực thi
    tools_called: list[str]  # tên các tool theo thứ tự
    prompt_tokens: int
    completion_tokens: int
    latency_seconds: float


def classify_error(exc: Exception) -> tuple[int, str, str]:
    """Đổi exception thành (HTTP status, detail.code, message). THỨ TỰ KIỂM TRA QUAN TRỌNG."""
    if isinstance(exc, UnknownToolError):
        return 422, "unknown_tool", f"Tool không được phép: {exc}"
    if isinstance(exc, MaxStepsExceededError):
        return 409, "max_steps_exceeded", str(exc)
    # APITimeoutError là lớp CON của APIConnectionError -> phải kiểm tra trước,
    # nếu không mọi timeout sẽ bị báo nhầm thành 503
    if isinstance(exc, openai.APITimeoutError):
        return 504, "llm_timeout", f"LLM không trả lời trong {settings.llm_timeout_seconds:g}s"
    if isinstance(exc, openai.APIConnectionError):
        return 503, "llm_unreachable", "Không kết nối được LLM (Ollama có đang chạy không?)"
    if isinstance(exc, openai.APIStatusError):
        return 502, "llm_api_error", f"LLM trả lỗi HTTP {exc.status_code}"
    if isinstance(exc, openai.APIError):
        return 502, "llm_api_error", "LLM trả lỗi"
    return 500, "internal_error", "Lỗi không lường trước"


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Body sai -> 422 cùng định dạng detail.code như các lỗi khác (client chỉ cần đọc 1 kiểu)."""
    if request.url.path == "/chat":
        metrics.record_rejected(422, "validation_error")
    log_event(
        "request_rejected",
        logging.WARNING,
        path=request.url.path,
        status=422,
        error_code="validation_error",
        error_count=len(exc.errors()),
    )
    return JSONResponse(
        status_code=422,
        content={"detail": {
            "code": "validation_error",
            "message": "Dữ liệu đầu vào không hợp lệ",
            "errors": jsonable_encoder(exc.errors()),
        }},
    )


@app.get("/health")
def health():
    # Không gọi LLM ở đây: /health phải nhanh và chỉ cho biết bản thân service còn sống
    return {"status": "ok", "service": "observant-ai", "model": settings.llm_model}


@app.get("/metrics")
def get_metrics():
    return Response(generate_latest(metrics.registry), media_type=CONTENT_TYPE_LATEST)


@app.post("/chat", response_model=ChatOutput)
async def chat(body: ChatInput) -> ChatOutput:
    request_id = uuid.uuid4().hex[:12]
    start = time.perf_counter()
    result = AgentResult(answer="")  # agent cập nhật dần -> lỗi giữa chừng vẫn biết đã tốn bao nhiêu
    try:
        await run_agent(body.message, request_id=request_id, result=result)
    except Exception as exc:  # noqa: BLE001 — mọi lỗi đều được phân loại + ghi log + metrics
        status, code, message = classify_error(exc)
        latency = time.perf_counter() - start
        cost = metrics.record_chat(status, latency, result.steps, result.prompt_tokens,
                                   result.completion_tokens, result.tools_called, error_code=code)
        log_event(
            "chat_failed",
            logging.ERROR if status >= 500 else logging.WARNING,
            request_id=request_id,
            status=status,
            error_code=code,
            error_type=type(exc).__name__,
            steps=result.steps,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            simulated_cost_usd=round(cost, 6),
            latency_ms=round(latency * 1000, 1),
        )
        raise HTTPException(
            status_code=status,
            detail={"code": code, "message": message, "request_id": request_id},
        ) from exc

    latency = time.perf_counter() - start
    cost = metrics.record_chat(200, latency, result.steps, result.prompt_tokens,
                               result.completion_tokens, result.tools_called)
    log_event(
        "chat_completed",
        request_id=request_id,
        status=200,
        steps=result.steps,
        tools_called=result.tools_called,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
        simulated_cost_usd=round(cost, 6),
        latency_ms=round(latency * 1000, 1),
        message_chars=len(body.message),  # chỉ độ dài, không ghi nội dung câu hỏi
    )
    return ChatOutput(
        request_id=request_id,
        answer=result.answer,
        steps=result.steps,
        tools_executed=result.tools_executed,
        tools_called=result.tools_called,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
        latency_seconds=round(latency, 3),
    )
