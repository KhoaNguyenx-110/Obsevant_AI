"""Test bộ đánh giá chọn tool: dữ liệu cases.json hợp lệ + chấm điểm đúng. Không cần Ollama."""

from app.tools import TOOL_REGISTRY
from evals.run_eval import compare, load_cases, rescore, score, summarize


def test_cases_file_is_valid():
    cases = load_cases()
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids)), "id bị trùng"
    for case in cases:
        assert case["category"] and case["question"]
        assert len(case["question"]) <= 2000  # giới hạn của ChatInput
        assert case["accept"], f"{case['id']} chưa có tập tool chấp nhận"
        for tool_set in case["accept"]:
            # Đổi tên/xóa tool mà quên sửa bộ đánh giá -> test này báo đỏ
            assert set(tool_set) <= TOOL_REGISTRY.keys(), f"{case['id']} có tool lạ: {tool_set}"


def test_score_exact_match_ignores_order_and_duplicates():
    accept = [["get_metrics", "get_recent_logs"]]
    assert score(["get_recent_logs", "get_metrics"], accept) == (True, "đúng")
    assert score(["get_metrics", "get_recent_logs", "get_metrics"], accept)[0] is True


def test_score_reports_missing_and_extra():
    accept = [["get_metrics", "get_recent_logs"]]
    assert score(["check_health"], accept) == (False, "thiếu get_metrics, get_recent_logs; thừa check_health")
    assert score(["get_metrics"], accept) == (False, "thiếu get_recent_logs")


def test_score_no_tool_case():
    assert score([], [[]]) == (True, "đúng")
    assert score(["check_health"], [[]]) == (False, "thừa check_health")


def test_score_accepts_alternative_and_compares_with_nearest():
    accept = [["check_health"], ["get_metrics", "get_recent_logs"]]
    assert score(["get_recent_logs", "get_metrics"], accept)[0] is True
    # Gần phương án 2 hơn (chỉ thiếu 1) -> lý do so với phương án 2
    assert score(["get_metrics"], accept) == (False, "thiếu get_recent_logs")


def test_summarize_counts_http_errors_as_failures():
    runs = [
        {"id": "h1", "category": "health", "passed": True, "status": 200, "latency_seconds": 4.0, "prompt_tokens": 700},
        {"id": "h1", "category": "health", "passed": False, "status": 200, "latency_seconds": 6.0, "prompt_tokens": 900},
        {"id": "d1", "category": "diagnose", "passed": False, "status": 409, "latency_seconds": 30.0},
    ]
    s = summarize(runs)
    assert (s["passed"], s["total"], s["pass_rate"], s["http_errors"]) == (1, 3, 33.3, 1)
    assert s["avg_latency_seconds"] == 5.0  # chỉ tính lượt HTTP 200
    assert s["avg_prompt_tokens"] == 800
    assert s["by_category"]["health"] == {"passed": 1, "total": 2, "rate": 50.0}
    assert s["by_case"]["d1"] == {"passed": 0, "total": 1, "rate": 0.0}


def test_compare_shows_totals_categories_and_changed_cases():
    def summary(rate, d2_passed):
        return {"pass_rate": rate, "avg_latency_seconds": 10.0, "avg_prompt_tokens": 1500,
                "by_category": {"diagnose": {"passed": d2_passed, "total": 3, "rate": round(d2_passed / 3 * 100, 1)}},
                "by_case": {"d1": {"passed": 3, "total": 3, "rate": 100.0},
                            "d2": {"passed": d2_passed, "total": 3, "rate": round(d2_passed / 3 * 100, 1)}}}

    lines = compare(summary(95.8, 2), summary(100.0, 3))

    assert lines[0] == "TỔNG       95.8% -> 100.0% (+4.2%)"
    assert "  diagnose  66.7% -> 100.0% (+33.3%)" in lines
    assert "  câu d2: 2/3 -> 3/3" in lines
    assert not any("câu d1" in line for line in lines)  # câu không đổi thì không in


def test_rescore_uses_current_cases_and_keeps_run_data():
    cases = [{"id": "d4", "category": "diagnose", "question": "q", "accept": [["get_recent_logs"]]}]
    old_runs = [
        {"id": "d4", "category": "diagnose", "attempt": 1, "passed": False, "reason": "thiếu get_metrics",
         "status": 200, "tools_called": ["get_recent_logs"], "latency_seconds": 17.0, "answer": "a"},
        {"id": "d4", "category": "diagnose", "attempt": 2, "passed": False, "reason": "HTTP 409 max_steps_exceeded",
         "status": 409, "error": "max_steps_exceeded", "tools_called": [], "latency_seconds": 30.0},
        {"id": "gone", "category": "x", "attempt": 1, "passed": True, "reason": "đúng",
         "status": 200, "tools_called": [], "latency_seconds": 1.0},
    ]

    runs = rescore(old_runs, cases)

    assert [r["passed"] for r in runs] == [True, False]  # câu "gone" không còn trong cases -> bỏ
    assert runs[0]["reason"] == "đúng" and runs[0]["answer"] == "a" and runs[0]["latency_seconds"] == 17.0
    assert runs[1]["reason"] == "HTTP 409 max_steps_exceeded"  # lượt lỗi HTTP vẫn là sai
