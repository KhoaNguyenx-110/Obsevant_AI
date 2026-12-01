"""Test /metrics của ObservantAI: counter/histogram tăng đúng, kể cả với request lỗi."""

import dataclasses

import httpx
import pytest
from prometheus_client.parser import text_string_to_metric_families

import app.agent as agent
from app.metrics import simulated_cost
from tests.conftest import answer, wants_tool


def read_metrics(client) -> dict[tuple, float]:
    """/metrics -> {(tên sample, nhãn đã sắp xếp): giá trị} để so sánh trước/sau."""
    values = {}
    for family in text_string_to_metric_families(client.get("/metrics").text):
        for s in family.samples:
            values[(s.name, tuple(sorted(s.labels.items())))] = s.value
    return values


def delta(before, after, name, **labels) -> float:
    key = (name, tuple(sorted(labels.items())))
    return after.get(key, 0.0) - before.get(key, 0.0)


def test_simulated_cost_matches_documented_example():
    # Ví dụ trong tài liệu: 100 input + 50 output = $0.0002 (mô phỏng)
    assert simulated_cost(100, 50) == pytest.approx(0.0002)


def test_metrics_endpoint_has_all_agent_metrics(client):
    text = client.get("/metrics").text
    for name in ["agent_requests_total", "agent_errors_total", "agent_latency_seconds_bucket",
                 "agent_steps_bucket", "agent_tokens_total", "agent_tool_calls_total",
                 "agent_simulated_cost_usd_total", "agent_simulated_cost_usd_per_request_bucket"]:
        assert name in text, name


def test_success_updates_counters(client, fake_llm, fake_target):
    fake_target({"/health": httpx.Response(200, json={"status": "ok"})})
    fake_llm(wants_tool("check_health"), answer("ok", prompt_tokens=100, completion_tokens=50))
    before = read_metrics(client)

    client.post("/chat", json={"message": "còn sống không?"})

    after = read_metrics(client)
    assert delta(before, after, "agent_requests_total", status="200") == 1
    assert delta(before, after, "agent_tool_calls_total", tool="check_health") == 1
    assert delta(before, after, "agent_tokens_total", type="prompt") == 110  # 10 (lượt 1) + 100 (lượt 2)
    assert delta(before, after, "agent_tokens_total", type="completion") == 55
    assert delta(before, after, "agent_steps_count") == 1
    assert delta(before, after, "agent_steps_sum") == 2  # request này dùng 2 lượt LLM
    assert delta(before, after, "agent_simulated_cost_usd_total") == pytest.approx(simulated_cost(110, 55))


def test_validation_error_is_counted(client, fake_llm):
    fake_llm()
    before = read_metrics(client)

    client.post("/chat", json={})

    after = read_metrics(client)
    assert delta(before, after, "agent_requests_total", status="422") == 1
    assert delta(before, after, "agent_errors_total", code="validation_error") == 1


def test_failed_request_still_counts_tokens_and_tools(client, fake_llm, fake_target, monkeypatch):
    """409 sau 3 lượt LLM: token và tool đã tiêu tốn vẫn phải được tính vào metrics/chi phí."""
    monkeypatch.setattr(agent, "settings", dataclasses.replace(agent.settings, max_steps=3))
    fake_target({"/health": httpx.Response(200, json={"status": "ok"})})
    fake_llm(wants_tool("check_health"), repeat_last=True)
    before = read_metrics(client)

    r = client.post("/chat", json={"message": "lặp mãi"})

    after = read_metrics(client)
    assert r.status_code == 409
    assert delta(before, after, "agent_requests_total", status="409") == 1
    assert delta(before, after, "agent_errors_total", code="max_steps_exceeded") == 1
    assert delta(before, after, "agent_tokens_total", type="prompt") == 30  # 3 lượt x 10
    assert delta(before, after, "agent_tool_calls_total", tool="check_health") == 2  # lượt 3 không chạy tool
    assert delta(before, after, "agent_steps_sum") == 3
