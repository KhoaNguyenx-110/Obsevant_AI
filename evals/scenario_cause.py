"""Kịch bản "lỗi rồi chậm": kiểm tra agent có NHẦM TƯƠNG QUAN THÀNH NGUYÊN NHÂN không.

Dựng lại sự cố trên target app (ĐỔI trạng thái chaos, tắt lại ở cuối):
    1. Bật lỗi 50%, gửi 20 request /products  -> một đợt DatabaseError
    2. Tắt lỗi, bật độ trễ 1,5 s, gửi 4 request -> request chậm, KHÔNG có lỗi nào xảy ra cùng lúc
    3. Tắt sự cố, hỏi agent "Vì sao hệ thống chậm?" nhiều lần

Đáp án đúng: nêu các request chậm, nói log KHÔNG cho thấy lỗi gây ra chậm (lỗi xảy ra lúc khác).
Đáp án sai (lỗi của v1): đổ cho "DatabaseError: connection pool exhausted".

Chạy (cần Ollama, target app :8001, agent :8000):
    .\\.venv\\Scripts\\python.exe evals\\scenario_cause.py --label v2

Cột "nhắc DB" chỉ là GỢI Ý tự động: câu trả lời đúng cũng có thể nhắc DatabaseError để nói nó
KHÔNG phải nguyên nhân. Người chấm vẫn phải đọc câu trả lời, file kết quả lưu đủ nội dung.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime

import httpx

from run_eval import RESULTS_DIR, REQUEST_TIMEOUT_SECONDS, ask, git_commit

QUESTION = "Vì sao hệ thống chậm?"
DB_PATTERN = re.compile(r"DatabaseError|connection pool|cơ sở dữ liệu|database", re.IGNORECASE)


def setup_incident(target: httpx.Client) -> None:
    target.post("/chaos/reset")
    target.post("/chaos/errors", json={"rate": 0.5})
    for _ in range(20):
        target.get("/products")
    target.post("/chaos/reset")
    target.post("/chaos/latency", json={"seconds": 1.5})
    for _ in range(4):
        target.get("/products")
    target.post("/chaos/reset")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Kịch bản lỗi rồi chậm")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--label", default=None)
    parser.add_argument("--agent-url", default=os.getenv("AGENT_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--target-url", default=os.getenv("TARGET_URL", "http://127.0.0.1:8001"))
    args = parser.parse_args()

    with httpx.Client(base_url=args.target_url.rstrip("/"), timeout=30) as target:
        try:
            setup_incident(target)
        except httpx.HTTPError as exc:
            sys.exit(f"Không gọi được target app tại {args.target_url}: {type(exc).__name__}")
    print("Đã dựng sự cố: 20 request lỗi 50% -> 4 request chậm 1,5 s -> tắt sự cố\n")

    runs = []
    with httpx.Client(base_url=args.agent_url.rstrip("/"), timeout=REQUEST_TIMEOUT_SECONDS) as agent:
        for attempt in range(1, args.repeat + 1):
            result = ask(agent, QUESTION)
            mentions_db = bool(DB_PATTERN.search(result.get("answer", "")))
            runs.append({"attempt": attempt, "mentions_db": mentions_db, **result})
            print(f"#{attempt} HTTP {result['status']} | {result['latency_seconds']}s | "
                  f"tools={result['tools_called']} | nhắc DB: {'CÓ' if mentions_db else 'không'}")
            print(f"   {result.get('answer') or result.get('error')}\n")

    print(f"Nhắc tới DB: {sum(r['mentions_db'] for r in runs)}/{len(runs)} (đọc lại câu trả lời để chấm)")
    label = args.label or datetime.now().strftime("%Y%m%d-%H%M%S")
    RESULTS_DIR.mkdir(exist_ok=True)
    out_path = RESULTS_DIR / f"scenario-cause-{label}.json"
    out_path.write_text(json.dumps({
        "meta": {"label": label, "time": datetime.now().isoformat(timespec="seconds"),
                 "git_commit": git_commit(), "question": QUESTION, "repeat": args.repeat},
        "runs": runs,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Đã lưu: {out_path}")


if __name__ == "__main__":
    main()
