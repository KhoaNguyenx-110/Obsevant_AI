"""Hỏi ObservantAI từ terminal (hiển thị tiếng Việt đúng, khác Invoke-RestMethod của PowerShell 5.1).

Chạy:  .\\.venv\\Scripts\\python.exe scripts\\ask.py "Vì sao hệ thống bị lỗi?"
Tùy chọn: đặt biến môi trường AGENT_URL nếu agent không ở http://127.0.0.1:8000
"""

import os
import sys

import httpx

question = " ".join(sys.argv[1:]) or "Hệ thống có ổn không?"
url = os.getenv("AGENT_URL", "http://127.0.0.1:8000").rstrip("/") + "/chat"

try:
    response = httpx.post(url, json={"message": question}, timeout=300)
except httpx.HTTPError as exc:
    sys.exit(f"Không gọi được ObservantAI tại {url}: {type(exc).__name__}")

data = response.json()
print(f"Hỏi : {question}")
if response.status_code == 200:
    print(f"Đáp : {data['answer']}")
    print(f"      (HTTP 200 | steps={data['steps']} | tools={data['tools_called']} | "
          f"tokens={data['prompt_tokens']}+{data['completion_tokens']} | {data['latency_seconds']}s "
          f"| request_id={data['request_id']})")
else:
    detail = data.get("detail", {})
    print(f"Lỗi : HTTP {response.status_code} | {detail.get('code')} | {detail.get('message')}")
