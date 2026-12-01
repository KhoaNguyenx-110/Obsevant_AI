"""Tạo traffic giả cho target app để /metrics và log có dữ liệu.

Chạy:  .\\.venv\\Scripts\\python.exe scripts\\generate_traffic.py [số_request] [url_gốc]
Ví dụ: .\\.venv\\Scripts\\python.exe scripts\\generate_traffic.py 20
"""

import random
import sys
from collections import Counter

import httpx

count = int(sys.argv[1]) if len(sys.argv) > 1 else 20
# 127.0.0.1 thay vì localhost: trên Windows "localhost" thử IPv6 trước -> chậm thêm ~2s mỗi request
base_url = sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8001"

# Phần lớn gọi /products; thỉnh thoảng gọi id không tồn tại để có lỗi 404 "bình thường"
paths = ["/products"] * 6 + ["/products/1", "/products/3", "/products/99", "/health"]

statuses = Counter()
with httpx.Client(base_url=base_url, timeout=30) as client:
    for i in range(count):
        path = random.choice(paths)
        try:
            status = client.get(path).status_code
        except httpx.HTTPError as exc:
            status = type(exc).__name__
        statuses[status] += 1
        print(f"{i + 1:>3}. GET {path:<14} -> {status}")

print("\nTổng kết:", dict(statuses))
