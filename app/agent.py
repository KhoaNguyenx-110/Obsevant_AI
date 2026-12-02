"""Vòng lặp agent: LLM -> (đề xuất tool) -> backend chạy tool -> kết quả quay lại LLM -> ...

Quy ước: 1 step = 1 lượt gọi LLM (không phải số tool call).
"""

import time
from dataclasses import dataclass, field

from app.config import settings
from app.llm import call_llm
from app.logs import log_event
from app.tools import TOOL_SCHEMAS, execute_tool

SYSTEM_PROMPT = (
    "Bạn là ObservantAI, trợ lý giám sát hệ thống (target app).\n"
    "- Chỉ dùng tiếng Việt (giữ nguyên thuật ngữ/thông báo lỗi tiếng Anh), không dùng chữ Hán. "
    "Trả lời tối đa 4 câu.\n"
    "- Hỏi về tình trạng hệ thống: PHẢI gọi tool lấy dữ liệu thật trước khi trả lời.\n"
    "- Chỉ hỏi còn sống/hoạt động không -> check_health.\n"
    "- Hỏi về lỗi, chậm, 'vì sao' -> gọi get_metrics VÀ get_recent_logs với minutes=10 "
    "(không cần check_health).\n"
    "- Chậm: dựa vào slow_requests_over_1s và log slow_request, KHÔNG chỉ dựa vào độ trễ trung bình. "
    "Lỗi: dựa vào errors_5xx, error_rate_5xx_percent và top_errors trong log.\n"
    "- get_metrics là số cộng dồn từ lúc khởi động; summary của get_recent_logs phản ánh tình hình gần đây.\n"
    "- Hỏi vì sao chậm: kết luận về nguyên nhân PHẢI theo đúng slow_cause_hint của get_recent_logs. "
    "Nếu hint nói log không cho thấy lỗi gây ra chậm thì KHÔNG được viết 'chậm do lỗi...' hay đoán "
    "nguyên nhân khác; chỉ nêu số request chậm, thời điểm (slow_time) và nói chưa rõ nguyên nhân.\n"
    "- Câu trả lời phải dẫn con số lấy từ tool và chỉ nêu nguyên nhân khi log cho thấy.\n"
    "- Tool báo reachable=false -> nói rõ không kết nối được hệ thống.\n"
    "- Câu hỏi kiến thức chung thì trả lời trực tiếp, không gọi tool.\n"
    "- Không bao giờ bịa số liệu."
)


class MaxStepsExceededError(Exception):
    """Đã dùng hết MAX_STEPS lượt LLM mà model vẫn đòi gọi tool -> HTTP 409."""


@dataclass
class AgentResult:
    answer: str
    steps: int = 0
    tools_executed: int = 0
    tools_called: list[str] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0


async def run_agent(
    user_message: str,
    max_steps: int | None = None,
    request_id: str = "-",
    result: AgentResult | None = None,
) -> AgentResult:
    """Chạy vòng lặp agent.

    `result` do người gọi truyền vào và được cập nhật DẦN trong lúc chạy: nếu giữa chừng có lỗi
    (timeout, 409...), người gọi vẫn biết đã tốn bao nhiêu lượt LLM / token / tool để ghi metrics.
    """
    max_steps = max_steps or settings.max_steps
    messages: list[dict] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_message},
    ]
    result = result if result is not None else AgentResult(answer="")

    for step in range(1, max_steps + 1):
        result.steps = step  # đếm cả lượt đang gọi (kể cả khi lượt này lỗi/timeout)
        llm = await call_llm(messages, tools=TOOL_SCHEMAS)
        result.prompt_tokens += llm.prompt_tokens
        result.completion_tokens += llm.completion_tokens

        # Model không cần tool nữa -> đây là câu trả lời cuối
        if not llm.tool_calls:
            result.answer = llm.content
            return result

        # Lượt cuối mà vẫn đòi tool: dừng luôn, vì chạy tool xong cũng không còn lượt để xử lý kết quả
        if step == max_steps:
            break

        messages.append(llm.to_assistant_message())
        for call in llm.tool_calls:
            tool_start = time.perf_counter()
            output = await execute_tool(call.name, call.arguments)  # UnknownToolError nổi lên main.py
            log_event(
                "tool_executed",
                request_id=request_id,
                step=step,
                tool=call.name,
                duration_ms=round((time.perf_counter() - tool_start) * 1000, 1),
                output_chars=len(output),  # chỉ ghi độ dài, không ghi nội dung
            )
            result.tools_executed += 1
            result.tools_called.append(call.name)
            messages.append({"role": "tool", "tool_call_id": call.id, "content": output})

    raise MaxStepsExceededError(f"Vượt MAX_STEPS={max_steps} lượt gọi LLM")
