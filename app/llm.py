"""Lớp gọi LLM. Mọi lời gọi model đi qua đây -> test chỉ cần mock 1 hàm call_llm()."""

from dataclasses import dataclass, field

from openai import AsyncOpenAI

from app.config import settings

# AsyncOpenAI: không chặn server trong lúc chờ model trả lời -> phục vụ được request khác
client = AsyncOpenAI(
    base_url=settings.llm_base_url,
    api_key=settings.llm_api_key,
    timeout=settings.llm_timeout_seconds,
    max_retries=settings.llm_max_retries,  # mặc định của SDK là 2 -> lỗi bị kéo dài gấp 3
)


@dataclass
class ToolCall:
    id: str  # id do model đặt; kết quả tool phải gửi lại kèm đúng id này
    name: str
    arguments: str  # chuỗi JSON do model sinh ra -> CHƯA tin được, phải kiểm tra


@dataclass
class LLMResult:
    content: str
    prompt_tokens: int
    completion_tokens: int
    tool_calls: list[ToolCall] = field(default_factory=list)

    def to_assistant_message(self) -> dict:
        """Tin nhắn role=assistant để nối vào lịch sử hội thoại (bắt buộc trước các tin role=tool)."""
        message: dict = {"role": "assistant", "content": self.content}
        if self.tool_calls:
            message["tool_calls"] = [
                {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments}}
                for c in self.tool_calls
            ]
        return message


async def call_llm(messages: list[dict], tools: list[dict] | None = None) -> LLMResult:
    """Gửi messages (+ danh sách tool được phép) cho model; trả về nội dung, tool_calls, token."""
    kwargs = {"model": settings.llm_model, "messages": messages}
    if tools:
        kwargs["tools"] = tools
    response = await client.chat.completions.create(**kwargs)

    message = response.choices[0].message
    usage = response.usage  # có provider không trả usage -> None
    return LLMResult(
        content=message.content or "",
        prompt_tokens=usage.prompt_tokens if usage else 0,
        completion_tokens=usage.completion_tokens if usage else 0,
        tool_calls=[
            ToolCall(id=c.id, name=c.function.name, arguments=c.function.arguments or "{}")
            for c in (message.tool_calls or [])
        ],
    )
