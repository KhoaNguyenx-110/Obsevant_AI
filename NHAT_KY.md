# Nhật ký học tập: ObservantAI

File này ghi tiến độ sau mỗi session. Đầu session mới, **đọc mục "Session tiếp theo" trước**.

---

## Session 1 (12/11/2026): Thống nhất kế hoạch

- Chọn làm dự án từ đầu, không dùng code mẫu (zip) của lab "AI Agent v1 trong 12 giờ".
- Chốt dùng Ollama cài trên Windows và Python 3.14.
- Chưa viết code.

## Session 2 (01/12/2026): Hoàn thành ObservantAI v1 ✅

### Đã làm

| Bước | Nội dung | Kết quả chính |
|---|---|---|
| 0 | Dọn lab FastAPI cũ, tạo `.venv` 3.14, `.env`, cài Ollama | Model chốt: **qwen3:4b-instruct** |
| 1 | `hello_llm.py` | Cold start 9,3 giây, khi model đã nạp 4,3 giây. Đã thấy 3 loại lỗi: NotFound, Connection, Timeout |
| 2 | Target app (:8001) | `/health`, `/products`, `/metrics`, log JSON, `/chaos/*` |
| 3 | ObservantAI `/health` + `/chat` | 200 / 422; không bịa khi chưa có dữ liệu |
| 4 | Tool `check_health` + vòng lặp agent + allowlist | Tool call đầu tiên; tool lạ trả 422, lặp mãi trả 409 |
| 5 | Tool `get_metrics` + `get_recent_logs`; MAX_STEPS 3 → 4 | Tìm ra đúng nguyên nhân "DatabaseError: connection pool exhausted" |
| 6 | Xử lý lỗi 504/503/502 + log JSON + `request_id` | Log không ghi nội dung câu hỏi hay câu trả lời |
| 7 | pytest với LLM giả | 26 test, sau Bước 8 là **31 test, ~0,4 giây**, không cần Ollama |
| 8 | `/metrics` của agent + chi phí mô phỏng | Token **vào** chiếm ~96% chi phí |
| 9 | Docker Compose 2 service | Volume log (agent chỉ đọc, `:ro`), chạy bằng user thường, cổng chỉ mở ở 127.0.0.1 |
| 10 | README, tag `v1`, push | https://github.com/KhoaNguyenx-110/Obsevant_AI |

Ghi chú: từ Bước 1 trở đi, Claude viết code theo yêu cầu "thực hiện cho tôi", rồi giải thích lại.

### Bài học kỹ thuật quan trọng
1. **`qwen3:4b` là bản thinking.** Mất 2 phút 38 giây cho một câu ngắn và lẫn `</think>` vào câu trả lời. Bản `qwen3:4b-instruct` chỉ mất khoảng 3 giây. Cách phát hiện: so ID (hash) của model trên trang tags của Ollama.
2. **Tốc độ sinh của máy là ~11–20 token/s.** Thời gian ≈ số token ÷ tốc độ, nên muốn nhanh thì phải **sinh ít token hơn**.
3. **Trên máy này, `localhost` chậm hơn `127.0.0.1` khoảng 2 giây** mỗi kết nối, vì Windows thử IPv6 trước. Vì vậy mọi URL đều dùng `127.0.0.1`.
4. **`APITimeoutError` là lớp con của `APIConnectionError`**, nên phải bắt timeout trước.
5. **SDK `openai` tự thử lại khi lỗi.** Thời gian chờ tối đa ≈ (retries + 1) × timeout. Đã đặt `LLM_MAX_RETRIES=1`.
6. **Metrics cộng dồn từ lúc khởi động** làm loãng số liệu khi có sự cố mới. Log phản ánh "gần đây" tốt hơn.
7. **Agent nhầm tương quan thành nguyên nhân.** Hỏi "vì sao chậm?" ngay sau một đợt lỗi database, agent đổ lỗi cho database. Hướng sửa ở v2.
8. **Test MAX_STEPS phải dùng LLM giả.** Prompt kiểu "hãy lặp vô hạn" không phải bằng chứng chắc chắn.
9. **Trong container, `127.0.0.1` là chính container đó.** Muốn gọi Ollama trên Windows phải dùng `host.docker.internal`.
10. **PowerShell 5.1 hiển thị sai tiếng Việt** trong response của `Invoke-RestMethod`. Dùng `scripts/ask.py` thay thế.

### Còn tồn đọng
- [ ] `ollama rm qwen3:4b` để xóa bản thinking (2,5 GB)
- [ ] `docker compose down` khi không dùng, vì 2 container đang chạy và chiếm RAM
- [ ] (Tùy chọn) xóa `python:latest` và container `trusting_wescoff`, nếu đúng là của lab cũ
- [ ] (Tùy chọn) đổi tên repo "Obsevant" thành "Observant" trên GitHub
- Repo cũ Project-11 vẫn còn commit có dòng co-author của Claude (remote `project11`). Chưa xử lý vì muốn gỡ phải force-push

---

## Session tiếp theo: kế hoạch

| # | Việc | Ai làm |
|---|---|---|
| 0 | Dọn các mục tồn đọng ở trên | Bạn |
| 1 | **Ôn v1**: tự trả lời 8 câu ở mục 12 của PDF; lần theo một request qua `main.py`, `agent.py`, `llm.py`, `tools.py`; làm 3 bài tập: (a) đảo thứ tự kiểm tra lỗi trong `classify_error()` rồi xem test báo đỏ, (b) đặt `MAX_STEPS=1` và giải thích vì sao trả 409, (c) **tự viết 1 test**: target sập thì `/chat` vẫn trả 200 và nói "không kết nối được" | **Tự làm** |
| 2 | **Bộ câu hỏi đánh giá**: khoảng 15 câu kèm tool đúng mong đợi, script tính % chọn đúng, làm mốc ban đầu | Cùng làm |
| 3 | **v2, tính năng 1**: `get_recent_logs` thêm tham số `minutes` (lọc theo thời gian); prompt "chỉ khẳng định nguyên nhân khi log cùng thời điểm cho thấy"; chạy lại kịch bản "lỗi rồi đến chậm" | Bạn gõ, Claude hướng dẫn |
| 4 | Chạy lại bộ đánh giá, so trước và sau | Bạn |

Các session sau: tự phát hiện bất thường (tác vụ nền kiểm tra theo ngưỡng, xem qua `GET /alerts`), rồi v3 (agent đề xuất hành động, có người duyệt mới chạy).

### Lệnh để bắt đầu lại nhanh
```powershell
# Local
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m uvicorn target_app.main:app --port 8001 --reload
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000 --reload
.\.venv\Scripts\python.exe scripts\ask.py "Hệ thống có ổn không?"

# Docker (mở Docker Desktop trước)
docker compose up --build -d
docker compose ps
```
