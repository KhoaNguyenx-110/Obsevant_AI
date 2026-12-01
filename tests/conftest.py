"""Cấu hình chung cho test. File này được pytest nạp TRƯỚC mọi test, trước cả khi import app.

Mục tiêu: test chạy được mà KHÔNG cần Ollama, KHÔNG cần target app, KHÔNG tốn token,
và KHÔNG ghi đè log thật trong thư mục logs/.
"""

import os
import tempfile
from pathlib import Path

# Đặt biến môi trường trước khi app.config được import (load_dotenv không ghi đè biến đã có)
_TMP = Path(tempfile.mkdtemp(prefix="observantai-tests-"))
os.environ["AGENT_LOG_PATH"] = str(_TMP / "agent.log")
os.environ["TARGET_LOG_PATH"] = str(_TMP / "target.log")
# Lưới an toàn: nếu test nào lỡ gọi LLM thật thì lỗi ngay thay vì âm thầm gọi Ollama
os.environ["LLM_BASE_URL"] = "http://127.0.0.1:9/v1"
os.environ["LLM_MAX_RETRIES"] = "0"
os.environ["MAX_STEPS"] = "4"

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.llm import LLMResult, ToolCall  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


class FakeLLM:
    """LLM giả: trả lần lượt các LLMResult đã soạn sẵn, ghi lại messages mỗi lượt để kiểm tra."""

    def __init__(self, *results: LLMResult | Exception, repeat_last: bool = False):
        self.results = list(results)
        self.repeat_last = repeat_last
        self.calls: list[list[dict]] = []

    async def __call__(self, messages, tools=None) -> LLMResult:
        self.calls.append([dict(m) for m in messages])
        index = len(self.calls) - 1
        if index >= len(self.results):
            if not self.repeat_last:
                raise AssertionError("FakeLLM bị gọi nhiều hơn số kết quả đã soạn")
            index = len(self.results) - 1
        result = self.results[index]
        if isinstance(result, Exception):
            raise result
        return result


def answer(text: str, prompt_tokens: int = 10, completion_tokens: int = 5) -> LLMResult:
    """Lượt LLM trả lời thẳng, không gọi tool."""
    return LLMResult(content=text, prompt_tokens=prompt_tokens, completion_tokens=completion_tokens)


def wants_tool(name: str, arguments: str = "{}", call_id: str = "call_1") -> LLMResult:
    """Lượt LLM đề xuất gọi 1 tool."""
    return LLMResult(content="", prompt_tokens=10, completion_tokens=5,
                     tool_calls=[ToolCall(id=call_id, name=name, arguments=arguments)])


@pytest.fixture
def fake_llm(monkeypatch):
    """Dùng: fake = fake_llm(answer("..."), ...) -> thay app.agent.call_llm bằng LLM giả."""

    def install(*results, repeat_last: bool = False) -> FakeLLM:
        fake = FakeLLM(*results, repeat_last=repeat_last)
        monkeypatch.setattr("app.agent.call_llm", fake)
        return fake

    return install


@pytest.fixture
def fake_target(monkeypatch):
    """Thay http_get của tools bằng hàm trả Response giả theo path (không cần target app chạy)."""

    def install(routes: dict[str, httpx.Response | Exception]) -> None:
        async def fake_http_get(path: str) -> httpx.Response:
            result = routes[path]
            if isinstance(result, Exception):
                raise result
            return result

        monkeypatch.setattr("app.tools.http_get", fake_http_get)

    return install
