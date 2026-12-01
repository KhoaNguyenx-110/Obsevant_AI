"""Test API /chat của ObservantAI: thành công, tool call, giới hạn bước, và bảng lỗi."""

import dataclasses
import json

import httpx
import openai
import pytest

import app.agent as agent
from tests.conftest import answer, wants_tool

FAKE_REQUEST = httpx.Request("POST", "http://llm/v1/chat/completions")


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_chat_success_without_tool(client, fake_llm):
    fake = fake_llm(answer("Docker là nền tảng container.", prompt_tokens=30, completion_tokens=8))

    r = client.post("/chat", json={"message": "Docker là gì?"})

    assert r.status_code == 200
    body = r.json()
    assert body["answer"] == "Docker là nền tảng container."
    assert body["steps"] == 1
    assert body["tools_executed"] == 0
    assert (body["prompt_tokens"], body["completion_tokens"]) == (30, 8)
    assert body["request_id"]
    # Lượt đầu luôn gửi system prompt + câu hỏi của người dùng
    assert [m["role"] for m in fake.calls[0]] == ["system", "user"]


@pytest.mark.parametrize("payload", [{}, {"message": ""}, {"message": 123}, {"message": "x" * 2001}])
def test_invalid_body_returns_422_validation_error(client, fake_llm, payload):
    fake = fake_llm()  # không được gọi lần nào

    r = client.post("/chat", json=payload)

    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "validation_error"
    assert fake.calls == []  # body sai bị chặn TRƯỚC khi gọi LLM


def test_tool_call(client, fake_llm, fake_target):
    fake_target({"/health": httpx.Response(200, json={"status": "ok"})})
    fake = fake_llm(wants_tool("check_health"), answer("Target app sống, status 200."))

    r = client.post("/chat", json={"message": "Target app còn sống không?"})

    assert r.status_code == 200
    body = r.json()
    assert body["steps"] == 2
    assert body["tools_executed"] == 1
    assert body["tools_called"] == ["check_health"]
    assert body["prompt_tokens"] == 20  # cộng dồn token của cả 2 lượt
    # Lượt 2: LLM phải nhận được tin role=tool chứa kết quả THẬT của tool
    tool_message = fake.calls[1][-1]
    assert tool_message["role"] == "tool"
    assert tool_message["tool_call_id"] == "call_1"
    assert json.loads(tool_message["content"])["status_code"] == 200


def test_unknown_tool_is_rejected(client, fake_llm, fake_target):
    fake_target({})  # nếu tool nào bị chạy, routes rỗng sẽ gây KeyError -> test fail
    fake_llm(wants_tool("delete_database"))

    r = client.post("/chat", json={"message": "xóa hết dữ liệu"})

    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "unknown_tool"


def test_invalid_tool_arguments_are_returned_to_llm(client, fake_llm, fake_target):
    fake_target({"/health": httpx.Response(200, json={"status": "ok"})})
    fake = fake_llm(wants_tool("check_health", arguments='{"url": "http://evil"}'), answer("Đã xử lý."))

    r = client.post("/chat", json={"message": "check"})

    assert r.status_code == 200  # không sập request
    tool_result = json.loads(fake.calls[1][-1]["content"])
    assert tool_result["error"] == "invalid_arguments"


def test_max_steps_is_hard_limit(client, fake_llm, fake_target, monkeypatch):
    """LLM giả cứ đòi gọi tool mãi: agent phải dừng đúng MAX_STEPS lượt và trả 409."""
    monkeypatch.setattr(agent, "settings", dataclasses.replace(agent.settings, max_steps=3))
    fake_target({"/health": httpx.Response(200, json={"status": "ok"})})
    fake = fake_llm(wants_tool("check_health"), repeat_last=True)

    r = client.post("/chat", json={"message": "lặp mãi"})

    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "max_steps_exceeded"
    assert len(fake.calls) == 3  # 1 step = 1 lượt LLM, không hơn


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (openai.APITimeoutError(request=FAKE_REQUEST), 504, "llm_timeout"),
        (openai.APIConnectionError(request=FAKE_REQUEST), 503, "llm_unreachable"),
        (openai.NotFoundError("model not found", response=httpx.Response(404, request=FAKE_REQUEST), body=None),
         502, "llm_api_error"),
    ],
    ids=["timeout", "unreachable", "api_error"],
)
def test_llm_errors_are_mapped(client, fake_llm, error, status, code):
    fake_llm(error)

    r = client.post("/chat", json={"message": "xin chào"})

    assert r.status_code == status
    detail = r.json()["detail"]
    assert detail["code"] == code
    assert detail["request_id"]


def test_timeout_is_not_reported_as_unreachable():
    """APITimeoutError là lớp con của APIConnectionError: thứ tự kiểm tra phải đúng."""
    assert issubclass(openai.APITimeoutError, openai.APIConnectionError)
