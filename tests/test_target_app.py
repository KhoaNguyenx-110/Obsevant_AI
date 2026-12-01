"""Test target app: chaos tạo lỗi/chậm đúng như mong muốn, metrics và log ghi nhận lại."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import target_app.main as target


@pytest.fixture
def target_client():
    target.chaos_state.update(latency_seconds=0.0, error_rate=0.0)  # mỗi test bắt đầu sạch
    yield TestClient(target.app)
    target.chaos_state.update(latency_seconds=0.0, error_rate=0.0)


def count_requests(client, path: str, status: str) -> float:
    for line in client.get("/metrics").text.splitlines():
        if line.startswith("target_requests_total{") and f'path="{path}"' in line and f'status="{status}"' in line:
            return float(line.rsplit(" ", 1)[1])
    return 0.0


def test_health_and_products(target_client):
    assert target_client.get("/health").json()["status"] == "ok"
    assert target_client.get("/products").status_code == 200
    assert target_client.get("/products/99").status_code == 404


def test_chaos_errors_increase_500_counter_and_log(target_client):
    before = count_requests(target_client, "/products", "500")
    target_client.post("/chaos/errors", json={"rate": 1.0})

    statuses = [target_client.get("/products").status_code for _ in range(3)]

    assert statuses == [500, 500, 500]
    assert count_requests(target_client, "/products", "500") == before + 3
    log_lines = [json.loads(x) for x in Path(target.LOG_PATH).read_text(encoding="utf-8").splitlines()]
    assert any(x["event"] == "request_failed" and "DatabaseError" in x["error"] for x in log_lines)


def test_chaos_input_is_validated(target_client):
    assert target_client.post("/chaos/errors", json={"rate": 2}).status_code == 422
    assert target_client.post("/chaos/latency", json={"seconds": -1}).status_code == 422


def test_chaos_and_metrics_paths_are_not_tracked(target_client):
    """/chaos và /metrics không được đếm -> agent đọc metrics không làm nhiễu số liệu."""
    target_client.post("/chaos/reset")
    target_client.get("/metrics")
    text = target_client.get("/metrics").text
    assert 'path="/chaos' not in text
    assert 'path="/metrics"' not in text
