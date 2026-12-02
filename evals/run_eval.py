"""Đánh giá việc CHỌN TOOL của ObservantAI: hỏi từng câu trong cases.json, so tool agent đã gọi
với tập tool đúng, rồi tính % đúng (tổng và theo nhóm câu hỏi).

Gọi agent qua HTTP như người dùng thật, nên đo được cả bản chạy local lẫn Docker Compose.
Cần chạy sẵn: Ollama, target app (:8001) và agent (:8000).

Chạy (từ thư mục gốc project):
    .\\.venv\\Scripts\\python.exe evals\\run_eval.py --label baseline
    .\\.venv\\Scripts\\python.exe evals\\run_eval.py --repeat 1 --only d2,o1   # thử nhanh vài câu

Vì sao lặp mỗi câu nhiều lần (--repeat, mặc định 3): LLM không tất định, cùng một câu có lần
chọn đúng có lần chọn sai. Chạy 1 lần thì kết quả chỉ là may/rủi.

Kết quả lưu ở evals/results/<label>.json (kèm model, commit git) để so sánh trước/sau khi sửa.

So sánh và chấm lại:
    ... run_eval.py --label v2 --compare baseline               # chạy mới rồi so với mốc
    ... run_eval.py --rescore baseline                          # chấm lại theo cases.json hiện tại,
                                                                # lưu baseline-cases-v<N>.json, không gọi LLM
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import httpx

EVAL_DIR = Path(__file__).resolve().parent
CASES_PATH = EVAL_DIR / "cases.json"
RESULTS_DIR = EVAL_DIR / "results"
REQUEST_TIMEOUT_SECONDS = 300  # câu chẩn đoán có thể mất ~20-30 s trên máy này


# ---------------------------------------------------------------------------
# Dữ liệu và chấm điểm (hàm thuần, không gọi mạng -> test được bằng pytest)
# ---------------------------------------------------------------------------
def load_case_file(path: Path = CASES_PATH) -> dict:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def load_cases(path: Path = CASES_PATH) -> list[dict]:
    return load_case_file(path)["cases"]


def score(tools_called: list[str], accept: list[list[str]]) -> tuple[bool, str]:
    """Đúng khi TẬP tool đã gọi trùng một trong các tập được chấp nhận.

    Dùng tập (set): không quan tâm thứ tự, gọi trùng 1 tool 2 lần vẫn tính là 1.
    Sai thì trả lý do so với tập chấp nhận GẦN NHẤT (ít khác biệt nhất).
    """
    actual = set(tools_called)
    acceptable = [set(a) for a in accept]
    if actual in acceptable:
        return True, "đúng"

    nearest = min(acceptable, key=lambda a: len(a ^ actual))
    reasons = []
    if missing := nearest - actual:
        reasons.append("thiếu " + ", ".join(sorted(missing)))
    if extra := actual - nearest:
        reasons.append("thừa " + ", ".join(sorted(extra)))
    return False, "; ".join(reasons)


RUN_GRADE_KEYS = {"id", "category", "attempt", "passed", "reason"}


def graded_run(case: dict, attempt: int, result: dict) -> dict:
    """Ghép kết quả gọi agent với điểm chấm. Lượt HTTP lỗi (vd 409) luôn tính là sai."""
    if result["status"] == 200:
        passed, reason = score(result["tools_called"], case["accept"])
    else:
        passed, reason = False, f"HTTP {result['status']} {result.get('error')}"
    return {"id": case["id"], "category": case["category"], "attempt": attempt,
            "passed": passed, "reason": reason, **result}


def rescore(runs: list[dict], cases: list[dict]) -> list[dict]:
    """Chấm lại các lượt chạy ĐÃ LƯU theo cases hiện tại, không gọi LLM.

    Dùng khi sửa đáp án trong cases.json: chấm lại MỌI kết quả cũ theo cùng một luật thì
    so sánh mới công bằng. Câu không còn trong cases thì bỏ qua.
    """
    by_id = {c["id"]: c for c in cases}
    return [
        graded_run(by_id[run["id"]], run["attempt"], {k: v for k, v in run.items() if k not in RUN_GRADE_KEYS})
        for run in runs if run["id"] in by_id
    ]


def _rate(passed: int, total: int) -> float:
    return round(passed / total * 100, 1) if total else 0.0


def summarize(runs: list[dict]) -> dict:
    """Gộp kết quả từng lượt chạy thành % đúng: tổng, theo nhóm, theo câu."""
    groups: dict[str, dict[str, list[dict]]] = {"category": defaultdict(list), "case": defaultdict(list)}
    for run in runs:
        groups["category"][run["category"]].append(run)
        groups["case"][run["id"]].append(run)

    def block(items: list[dict]) -> dict:
        passed = sum(r["passed"] for r in items)
        return {"passed": passed, "total": len(items), "rate": _rate(passed, len(items))}

    ok_runs = [r for r in runs if r["status"] == 200]
    passed = sum(r["passed"] for r in runs)
    return {
        "pass_rate": _rate(passed, len(runs)),
        "passed": passed,
        "total": len(runs),
        "http_errors": len(runs) - len(ok_runs),
        # Chỉ tính trên lượt HTTP 200 (lượt lỗi không có số token)
        "avg_latency_seconds": round(sum(r["latency_seconds"] for r in ok_runs) / len(ok_runs), 2) if ok_runs else 0.0,
        "avg_prompt_tokens": round(sum(r["prompt_tokens"] for r in ok_runs) / len(ok_runs)) if ok_runs else 0,
        "by_category": {name: block(items) for name, items in sorted(groups["category"].items())},
        "by_case": {name: block(items) for name, items in groups["case"].items()},
    }


def compare(old: dict, new: dict) -> list[str]:
    """So 2 summary (vd baseline và v2): tổng, theo nhóm, và các câu thay đổi tỉ lệ đúng."""
    def delta(a: float, b: float, unit: str = "") -> str:
        return f"{a}{unit} -> {b}{unit} ({b - a:+.1f}{unit})"

    lines = [
        f"TỔNG       {delta(old['pass_rate'], new['pass_rate'], '%')}",
        f"Thời gian  {delta(old['avg_latency_seconds'], new['avg_latency_seconds'], 's')}",
        f"Prompt tok {delta(old['avg_prompt_tokens'], new['avg_prompt_tokens'])}",
    ]
    for name, b in new["by_category"].items():
        if name in old["by_category"]:
            lines.append(f"  {name:<9} {delta(old['by_category'][name]['rate'], b['rate'], '%')}")
    for cid, b in new["by_case"].items():
        before = old["by_case"].get(cid)
        if before and before["rate"] != b["rate"]:
            lines.append(f"  câu {cid}: {before['passed']}/{before['total']} -> {b['passed']}/{b['total']}")
    return lines


# ---------------------------------------------------------------------------
# Gọi agent
# ---------------------------------------------------------------------------
def ask(client: httpx.Client, question: str) -> dict:
    """Gửi 1 câu tới POST /chat. Không ném lỗi: lỗi HTTP/mạng được ghi lại như một kết quả sai."""
    start = time.perf_counter()
    try:
        response = client.post("/chat", json={"message": question})
    except httpx.HTTPError as exc:
        return {"status": None, "error": type(exc).__name__, "tools_called": [],
                "latency_seconds": round(time.perf_counter() - start, 2)}

    data = response.json()
    if response.status_code != 200:
        # vd 409 max_steps_exceeded: agent không trả lời được -> tính là sai
        return {"status": response.status_code, "error": data.get("detail", {}).get("code"),
                "tools_called": [], "latency_seconds": round(time.perf_counter() - start, 2)}
    return {
        "status": 200,
        "tools_called": data["tools_called"],
        "steps": data["steps"],
        "prompt_tokens": data["prompt_tokens"],
        "completion_tokens": data["completion_tokens"],
        "latency_seconds": data["latency_seconds"],
        "answer": data["answer"],  # câu hỏi là dữ liệu giả lập -> lưu để xem lại chất lượng trả lời
    }


def git_commit() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                             cwd=EVAL_DIR, timeout=5)
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Đánh giá chọn tool của ObservantAI")
    parser.add_argument("--repeat", type=int, default=3, help="số lần hỏi mỗi câu (mặc định 3)")
    parser.add_argument("--label", default=None, help="tên file kết quả, vd baseline (mặc định theo giờ)")
    parser.add_argument("--only", default=None, help="chỉ chạy các id, phân cách bằng dấu phẩy, vd d2,o1")
    parser.add_argument("--agent-url", default=os.getenv("AGENT_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--no-save", action="store_true", help="không lưu file kết quả")
    parser.add_argument("--compare", default=None, help="so với kết quả đã lưu, vd baseline")
    parser.add_argument("--rescore", default=None,
                        help="KHÔNG gọi agent: chấm lại kết quả đã lưu (vd baseline) theo cases.json hiện tại")
    return parser.parse_args()


def load_report(label: str) -> dict:
    path = RESULTS_DIR / f"{label}.json"
    if not path.exists():
        sys.exit(f"Không thấy {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def run_live(args: argparse.Namespace, cases: list[dict]) -> tuple[list[dict], str | None]:
    """Hỏi agent thật từng câu x repeat lần. Trả về (các lượt chạy đã chấm, tên model)."""
    client = httpx.Client(base_url=args.agent_url.rstrip("/"), timeout=REQUEST_TIMEOUT_SECONDS)
    try:
        model = client.get("/health").json().get("model")
    except httpx.HTTPError as exc:
        sys.exit(f"Không gọi được agent tại {args.agent_url}: {type(exc).__name__}")

    # Làm nóng: lượt đầu phải nạp model vào RAM (~10 s), không tính vào kết quả
    print(f"Agent {args.agent_url} | model {model} | làm nóng model...")
    ask(client, "Xin chào")

    total = len(cases) * args.repeat
    print(f"Chạy {len(cases)} câu x {args.repeat} lần = {total} lượt\n")
    runs: list[dict] = []
    for case in cases:
        for attempt in range(1, args.repeat + 1):
            run = graded_run(case, attempt, ask(client, case["question"]))
            runs.append(run)
            tools = ", ".join(run["tools_called"]) or "(không tool)"
            print(f"[{len(runs):>2}/{total}] {case['id']} #{attempt} {'ĐÚNG' if run['passed'] else 'SAI '} "
                  f"{run['latency_seconds']:>5.1f}s  {tools}" + ("" if run["passed"] else f"  <- {run['reason']}"))
    client.close()
    return runs, model


def print_summary(summary: dict, cases: list[dict]) -> None:
    print(f"\nTỔNG: {summary['passed']}/{summary['total']} = {summary['pass_rate']}% chọn đúng tool "
          f"| lỗi HTTP: {summary['http_errors']} | TB {summary['avg_latency_seconds']}s, "
          f"{summary['avg_prompt_tokens']} prompt token/câu")
    for name, b in summary["by_category"].items():
        print(f"  {name:<9} {b['passed']:>2}/{b['total']:<2} = {b['rate']}%")
    failed = {cid: b for cid, b in summary["by_case"].items() if b["rate"] < 100}
    if failed:
        questions = {c["id"]: c["question"] for c in cases}
        print("Câu chưa đúng 100%:")
        for cid, b in failed.items():
            print(f"  {cid} {b['passed']}/{b['total']}  {questions[cid]}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # in tiếng Việt đúng cả khi chuyển hướng ra file
    args = parse_args()

    # Đọc file so sánh TRƯỚC khi chạy: sai tên thì báo ngay, không đợi 8 phút
    old_summary = load_report(args.compare)["summary"] if args.compare else None

    case_file = load_case_file()
    cases_version = case_file.get("version", 1)
    cases = case_file["cases"]
    if args.only:
        wanted = {x.strip() for x in args.only.split(",")}
        cases = [c for c in cases if c["id"] in wanted]
        if not cases:
            sys.exit(f"Không có câu nào khớp --only {args.only}")

    if args.rescore:
        source = load_report(args.rescore)
        runs = rescore(source["runs"], cases)
        print(f"Chấm lại '{args.rescore}' theo cases.json v{cases_version} (không gọi LLM)")
        for old, new in zip((r for r in source["runs"] if r["id"] in {c["id"] for c in cases}), runs):
            if old["passed"] != new["passed"]:
                print(f"  {new['id']} #{new['attempt']}: {'ĐÚNG' if old['passed'] else 'SAI'} -> "
                      f"{'ĐÚNG' if new['passed'] else 'SAI'}  ({', '.join(new['tools_called'])})")
        label = args.label or f"{args.rescore}-cases-v{cases_version}"
        # Giữ nguyên thông tin lượt chạy gốc (model, commit, thời điểm), chỉ thêm dấu vết chấm lại
        meta = {**source["meta"], "label": label, "rescored_from": args.rescore,
                "rescored_at": datetime.now().isoformat(timespec="seconds")}
    else:
        runs, model = run_live(args, cases)
        label = args.label or datetime.now().strftime("run-%Y%m%d-%H%M%S")
        meta = {
            "label": label,
            "time": datetime.now().isoformat(timespec="seconds"),
            "model": model,
            "git_commit": git_commit(),
            "agent_url": args.agent_url,
            "repeat": args.repeat,
            "case_ids": [c["id"] for c in cases],
        }
    meta.update(cases_version=cases_version, compared_with=args.compare)

    summary = summarize(runs)
    print_summary(summary, cases)
    if old_summary:
        print(f"\nSo với {args.compare}:")
        print("\n".join(compare(old_summary, summary)))

    if args.no_save:
        return
    RESULTS_DIR.mkdir(exist_ok=True)
    out_path = RESULTS_DIR / f"{label}.json"
    report = {"meta": meta, "summary": summary, "runs": runs}
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nĐã lưu: {out_path}")


if __name__ == "__main__":
    main()
