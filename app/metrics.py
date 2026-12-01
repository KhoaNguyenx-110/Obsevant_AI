"""Metrics Prometheus của chính ObservantAI: agent giám sát cũng phải được giám sát.

Counter  : chỉ tăng trong vòng đời process (request, lỗi, token, tool, chi phí).
Histogram: gom quan sát vào các khoảng (latency, steps, chi phí mỗi request).
Restart process -> mọi số liệu về 0 (chưa có Prometheus server lưu lịch sử).
"""

from prometheus_client import CollectorRegistry, Counter, Histogram

# CHI PHÍ MÔ PHỎNG, KHÔNG PHẢI GIÁ THẬT (Ollama chạy local thì miễn phí).
# Dùng để tập thói quen theo dõi chi phí trước khi chuyển sang API trả tiền.
SIM_COST_PER_1K_INPUT_USD = 0.001
SIM_COST_PER_1K_OUTPUT_USD = 0.002

registry = CollectorRegistry()  # registry riêng: /metrics chỉ chứa metric của agent

REQUESTS = Counter("agent_requests_total", "Request đến /chat theo HTTP status", ["status"], registry=registry)
ERRORS = Counter("agent_errors_total", "Lỗi theo detail.code", ["code"], registry=registry)
LATENCY = Histogram(
    "agent_latency_seconds", "Độ trễ mỗi request /chat",
    buckets=(0.5, 1, 2, 5, 10, 20, 30, 60, 120), registry=registry,
)
STEPS = Histogram(
    "agent_steps", "Số lượt gọi LLM mỗi request",
    buckets=(1, 2, 3, 4, 5, 6, 8, 10), registry=registry,
)
TOKENS = Counter("agent_tokens_total", "Token theo usage LLM báo về", ["type"], registry=registry)
TOOL_CALLS = Counter("agent_tool_calls_total", "Số tool đã thực thi theo tên", ["tool"], registry=registry)
COST_TOTAL = Counter("agent_simulated_cost_usd_total", "Tổng chi phí MÔ PHỎNG (USD)", registry=registry)
COST_PER_REQUEST = Histogram(
    "agent_simulated_cost_usd_per_request", "Chi phí MÔ PHỎNG mỗi request (USD)",
    buckets=(0.00001, 0.00005, 0.0001, 0.0005, 0.001, 0.005, 0.01), registry=registry,
)


def simulated_cost(prompt_tokens: int, completion_tokens: int) -> float:
    """Ví dụ: 100 token vào + 50 token ra = 0.0001 + 0.0001 = 0.0002 USD (mô phỏng)."""
    return prompt_tokens / 1000 * SIM_COST_PER_1K_INPUT_USD + completion_tokens / 1000 * SIM_COST_PER_1K_OUTPUT_USD


def record_chat(status: int, latency_seconds: float, steps: int, prompt_tokens: int,
                completion_tokens: int, tools_called: list[str], error_code: str | None = None) -> float:
    """Ghi metrics cho 1 request /chat (thành công HOẶC thất bại). Trả về chi phí mô phỏng."""
    REQUESTS.labels(status=str(status)).inc()
    if error_code:
        ERRORS.labels(code=error_code).inc()
    LATENCY.observe(latency_seconds)
    if steps:
        STEPS.observe(steps)
    TOKENS.labels(type="prompt").inc(prompt_tokens)
    TOKENS.labels(type="completion").inc(completion_tokens)
    for tool in tools_called:
        TOOL_CALLS.labels(tool=tool).inc()
    cost = simulated_cost(prompt_tokens, completion_tokens)
    COST_TOTAL.inc(cost)
    COST_PER_REQUEST.observe(cost)
    return cost


def record_rejected(status: int, error_code: str) -> None:
    """Request bị chặn trước khi tới agent (vd body sai): chỉ đếm request + lỗi."""
    REQUESTS.labels(status=str(status)).inc()
    ERRORS.labels(code=error_code).inc()
