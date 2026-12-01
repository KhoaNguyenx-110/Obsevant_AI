"""Test từng tool riêng lẻ (không qua LLM): tóm tắt metrics, đọc log, xử lý target sập."""

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from prometheus_client import CollectorRegistry, Counter, Histogram, generate_latest

from app import tools
from app.config import settings


def run(coro):
    return asyncio.run(coro)


def sample_metrics_text() -> str:
    """Sinh /metrics bằng chính prometheus_client, giống hệt định dạng target app trả về."""
    registry = CollectorRegistry()
    requests = Counter("target_requests_total", "x", ["method", "path", "status"], registry=registry)
    latency = Histogram("target_request_latency_seconds", "x", ["path"],
                        buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10), registry=registry)
    for _ in range(8):
        requests.labels("GET", "/products", "200").inc()
        latency.labels("/products").observe(0.1)
    for _ in range(2):
        requests.labels("GET", "/products", "500").inc()
        latency.labels("/products").observe(1.5)  # 2 request chậm > 1s
    requests.labels("GET", "/health", "200").inc()
    latency.labels("/health").observe(0.01)
    return generate_latest(registry).decode()


def test_get_metrics_summarizes_per_path(fake_target):
    fake_target({"/metrics": httpx.Response(200, text=sample_metrics_text())})

    result = run(tools.get_metrics(tools.GetMetricsArgs()))

    products = result["paths"]["/products"]
    assert products["requests"] == 10
    assert products["by_status"] == {"200": 8, "500": 2}
    assert products["error_rate_5xx_percent"] == 20.0
    assert products["avg_latency_ms"] == 380.0  # (8*0.1 + 2*1.5) / 10 = 0.38s
    assert products["slow_requests_over_1s"] == 2
    assert "/health" in result["paths"]


def test_get_metrics_path_filter(fake_target):
    fake_target({"/metrics": httpx.Response(200, text=sample_metrics_text())})

    result = run(tools.get_metrics(tools.GetMetricsArgs(path="/health")))

    assert list(result["paths"]) == ["/health"]


@pytest.mark.parametrize("tool_name", ["check_health", "get_metrics"])
def test_tools_report_unreachable_target(fake_target, tool_name):
    """Target sập không phải lỗi của agent: tool trả reachable=false cho LLM, không ném exception."""
    fake_target({"/health": httpx.ConnectError("refused"), "/metrics": httpx.ConnectError("refused")})

    result = json.loads(run(tools.execute_tool(tool_name, "{}")))

    assert result["reachable"] is False


def write_log(lines: list[dict]) -> None:
    path = Path(settings.target_log_path)
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")


def test_get_recent_logs_summary_and_filter():
    write_log(
        [{"ts": "2026-12-01T04:00:00.000+00:00", "level": "info", "event": "request", "status": 200}] * 5
        + [{"ts": "2026-12-01T04:00:01.000+00:00", "level": "error", "event": "request_failed",
            "error": "DatabaseError: connection pool exhausted"},
           {"ts": "2026-12-01T04:00:01.000+00:00", "level": "error", "event": "request", "status": 500},
           {"ts": "2026-12-01T04:00:02.000+00:00", "level": "warning", "event": "slow_request", "status": 200}]
    )

    result = run(tools.get_recent_logs(tools.GetRecentLogsArgs(level="error")))

    summary = result["summary_last_200_lines"]
    assert summary["requests"] == 7  # 5 + 1 (500) + 1 (slow)
    assert summary["errors_5xx"] == 1
    assert summary["slow_requests_over_1s"] == 1
    assert summary["top_errors"] == {"DatabaseError: connection pool exhausted": 1}
    assert result["returned"] == 2  # chỉ các dòng level=error
    assert result["lines"][0].startswith("04:00:01 error request_failed")


def test_get_recent_logs_clamps_lines():
    """Model xin 100 dòng -> bị kẹp về tối đa 30 (bảo vệ context 4096 token)."""
    assert tools.GetRecentLogsArgs(lines=100).lines == tools.MAX_LOG_LINES
    assert tools.GetRecentLogsArgs(lines=0).lines == 1


def test_get_recent_logs_missing_file(monkeypatch, tmp_path):
    monkeypatch.setattr(tools, "settings", type(settings)(**{**settings.__dict__,
                                                             "target_log_path": str(tmp_path / "none.log")}))

    result = run(tools.get_recent_logs(tools.GetRecentLogsArgs()))

    assert result["available"] is False


def test_execute_tool_rejects_unknown_tool():
    with pytest.raises(tools.UnknownToolError):
        run(tools.execute_tool("rm_rf", "{}"))
