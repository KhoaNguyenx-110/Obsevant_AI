"""Test từng tool riêng lẻ (không qua LLM): tóm tắt metrics, đọc log, xử lý target sập."""

import asyncio
import json
from datetime import datetime, timedelta, timezone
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

    summary = result["summary"]
    assert result["window"] == "200 dòng log cuối"
    assert summary["requests"] == 7  # 5 + 1 (500) + 1 (slow)
    assert summary["errors_5xx"] == 1
    assert summary["slow_requests_over_1s"] == 1
    assert summary["top_errors"] == {"DatabaseError: connection pool exhausted": 1}
    assert result["returned"] == 2  # chỉ các dòng level=error
    assert result["lines"][0].startswith("04:00:01 error request_failed")


def ago(seconds: float) -> str:
    """Timestamp ISO (UTC) cách hiện tại `seconds` giây, cùng định dạng log của target app."""
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat(timespec="milliseconds")


def test_get_recent_logs_minutes_drops_old_incident():
    """Kịch bản 'lỗi cũ, chậm mới': lọc 10 phút thì lỗi DB 30 phút trước không còn trong tóm tắt."""
    write_log(
        [{"ts": ago(1800), "level": "error", "event": "request_failed", "error": "DatabaseError: x"},
         {"ts": ago(1800), "level": "error", "event": "request", "status": 500},
         {"ts": ago(60), "level": "warning", "event": "slow_request", "status": 200, "latency_ms": 1500},
         {"ts": "not-a-time", "level": "info", "event": "request", "status": 200}]  # ts hỏng -> bị bỏ khi lọc
    )

    everything = run(tools.get_recent_logs(tools.GetRecentLogsArgs()))
    recent = run(tools.get_recent_logs(tools.GetRecentLogsArgs(minutes=10)))

    assert everything["summary"]["errors_5xx"] == 1  # không lọc: lỗi cũ vẫn bị tính
    assert recent["window"] == "10 phút gần nhất"
    assert recent["summary"]["errors_5xx"] == 0
    assert recent["summary"]["top_errors"] == {}
    assert recent["summary"]["slow_requests_over_1s"] == 1
    assert recent["summary"]["requests"] == 1


def test_get_recent_logs_errors_before_slowness_do_not_overlap():
    """Kịch bản 'lỗi rồi chậm ngay sau' (cách nhau vài giây): lỗi xảy ra TRƯỚC khi request chậm bắt đầu."""
    write_log(
        [{"ts": ago(20), "level": "error", "event": "request", "status": 500},
         {"ts": ago(19), "level": "error", "event": "request", "status": 500},
         # kết thúc 15s trước, chạy 1,5s -> bắt đầu 16,5s trước: sau 2 lỗi trên
         {"ts": ago(15), "level": "warning", "event": "slow_request", "status": 200, "latency_ms": 1500},
         {"ts": ago(13), "level": "warning", "event": "slow_request", "status": 404, "latency_ms": 1500}]
    )

    summary = run(tools.get_recent_logs(tools.GetRecentLogsArgs(minutes=10)))["summary"]

    assert summary["errors_5xx"] == 2
    assert summary["slow_by_status"] == {"200": 1, "404": 1}
    assert summary["errors_5xx_during_slow_requests"] == 0
    assert summary["errors_time"] and summary["slow_time"]
    assert "KHÔNG cho thấy lỗi gây ra chậm" in summary["slow_cause_hint"]


def test_slow_cause_hint_rules():
    assert tools.slow_cause_hint(slow_count=0, error_count=5, errors_during_slow=0) is None
    assert "cùng lúc" in tools.slow_cause_hint(slow_count=3, error_count=5, errors_during_slow=2)
    assert "KHÔNG cho thấy" in tools.slow_cause_hint(slow_count=3, error_count=5, errors_during_slow=0)
    assert "không ghi nguyên nhân" in tools.slow_cause_hint(slow_count=3, error_count=0, errors_during_slow=0)


def test_get_recent_logs_error_between_two_slow_waves_is_not_counted():
    """2 đợt chậm cách xa nhau, lỗi nằm GIỮA: không request chậm nào đang chạy lúc lỗi -> 0."""
    write_log(
        [{"ts": ago(300), "level": "warning", "event": "slow_request", "status": 200, "latency_ms": 1500},
         {"ts": ago(100), "level": "error", "event": "request", "status": 500, "latency_ms": 5},
         {"ts": ago(10), "level": "warning", "event": "slow_request", "status": 200, "latency_ms": 1500}]
    )

    summary = run(tools.get_recent_logs(tools.GetRecentLogsArgs(minutes=10)))["summary"]

    assert summary["errors_5xx_during_slow_requests"] == 0


def test_get_recent_logs_errors_during_slowness_are_counted():
    """Lỗi xảy ra trong lúc 1 request chậm đang chạy, hoặc chính request lỗi bị chậm -> được tính."""
    write_log(
        # request chậm chạy trong khoảng [16,5s; 15s] trước -> lỗi lúc 16s trước nằm trong đó
        [{"ts": ago(16), "level": "error", "event": "request", "status": 500, "latency_ms": 5},
         {"ts": ago(15), "level": "warning", "event": "slow_request", "status": 200, "latency_ms": 1500},
         # vừa lỗi vừa chậm: target ghi là event "request" level error, không phải slow_request
         {"ts": ago(5), "level": "error", "event": "request", "status": 500, "latency_ms": 1500}]
    )

    summary = run(tools.get_recent_logs(tools.GetRecentLogsArgs(minutes=10)))["summary"]

    assert summary["slow_requests_over_1s"] == 2  # tính cả request 500 chậm
    assert summary["slow_by_status"] == {"200": 1, "500": 1}
    assert summary["errors_5xx_during_slow_requests"] == 2


def test_get_recent_logs_clamps_lines_and_minutes():
    """Model xin 100 dòng -> bị kẹp về tối đa 30 (bảo vệ context 4096 token); minutes kẹp 1..60."""
    assert tools.GetRecentLogsArgs(lines=100).lines == tools.MAX_LOG_LINES
    assert tools.GetRecentLogsArgs(lines=0).lines == 1
    assert tools.GetRecentLogsArgs(minutes=1000).minutes == tools.MAX_WINDOW_MINUTES
    assert tools.GetRecentLogsArgs(minutes=0).minutes == 1
    assert tools.GetRecentLogsArgs().minutes is None


def test_get_recent_logs_missing_file(monkeypatch, tmp_path):
    monkeypatch.setattr(tools, "settings", type(settings)(**{**settings.__dict__,
                                                             "target_log_path": str(tmp_path / "none.log")}))

    result = run(tools.get_recent_logs(tools.GetRecentLogsArgs()))

    assert result["available"] is False


def test_execute_tool_rejects_unknown_tool():
    with pytest.raises(tools.UnknownToolError):
        run(tools.execute_tool("rm_rf", "{}"))
