"""Bước 1: gọi LLM lần đầu qua API chuẩn Chat Completions (Ollama /v1 hoặc provider).

Chạy:  .\\.venv\\Scripts\\python.exe hello_llm.py ["câu hỏi tùy chọn"]
"""

import os
import sys
import time

from dotenv import load_dotenv
from openai import OpenAI

# Nạp biến từ .env (biến môi trường đã có sẵn sẽ KHÔNG bị ghi đè)
load_dotenv()

base_url = os.getenv("LLM_BASE_URL")
model = os.getenv("LLM_MODEL")
api_key = os.getenv("LLM_API_KEY")
# os.getenv luôn trả về chuỗi -> ép sang float
timeout = float(os.getenv("LLM_TIMEOUT_SECONDS", "60"))

# Khi chạy trực tiếp trên Windows, host.docker.internal (dùng cho container) -> localhost
if base_url and "host.docker.internal" in base_url:
    base_url = base_url.replace("host.docker.internal", "localhost")

client = OpenAI(base_url=base_url, api_key=api_key, timeout=timeout)

# Câu hỏi lấy từ dòng lệnh nếu có, không thì dùng câu mặc định
question = sys.argv[1] if len(sys.argv) > 1 else "Docker là gì? Trả lời trong 1 câu."

messages = [
    {"role": "system", "content": "Bạn là trợ lý kỹ thuật. Trả lời bằng tiếng Việt, ngắn gọn."},
    {"role": "user", "content": question},
]

# perf_counter: đồng hồ chính xác, chuyên để đo khoảng thời gian
start = time.perf_counter()
response = client.chat.completions.create(model=model, messages=messages)
latency = time.perf_counter() - start

answer = response.choices[0].message.content
usage = response.usage  # có provider không trả usage -> có thể là None

print("model:", model)
print("base_url:", base_url)
print("answer:", answer)
print("latency_seconds:", round(latency, 3))
if usage:
    print("prompt_tokens:", usage.prompt_tokens)
    print("completion_tokens:", usage.completion_tokens)
else:
    print("usage: provider không trả thông tin token")
