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

## Session 3 (02/12/2026): Bộ đánh giá + v2 tính năng 1 ✅

Bỏ qua Bước 0 (dọn dẹp) và Bước 1 (tự ôn v1) của kế hoạch, làm thẳng Bước 2 → 4. Code do Claude viết theo yêu cầu "bạn code", **chờ bạn và cô giảng viên review**.

### Đã làm

| Bước | Nội dung | Kết quả chính |
|---|---|---|
| 2 | Bộ đánh giá chọn tool: `evals/cases.json` (16 câu, 6 nhóm), `evals/run_eval.py` (mỗi câu hỏi 3 lần, chấm theo tập tool) | Mốc ban đầu **95,8%** (46/48). Sai ở d2 (thừa `check_health`) và d4 (thiếu log) |
| 3 | v2: `get_recent_logs` thêm `minutes`, thời điểm lỗi và chậm, số lỗi xảy ra **trong lúc** request chậm, và **`slow_cause_hint`** do code rút ra; sửa prompt | Kịch bản "lỗi rồi chậm": v1 **0/3**, v2 chỉ có dữ kiện **1/3**, v2 có hint **5/5** |
| 4 | Chạy lại bộ đánh giá; nâng `cases.json` lên v2 (d4 chấp nhận thêm `[get_recent_logs]`); thêm `--compare`, `--rescore` | Chấm cùng luật: mốc 95,8%, v2 **97,9%**. Mỗi câu thêm khoảng 4 giây và khoảng 300 token |

Test: từ 31 lên **44**, tất cả pass, chạy trong khoảng 0,5 giây.

### Bài học
1. **Model nhỏ đọc đúng số liệu nhưng suy luận nhân quả sai.** Dù tool đã báo "không có lỗi trong lúc chậm", model 4B vẫn viết "chậm do DatabaseError". Cách hiệu quả: **code rút ra kết luận** bằng luật, LLM chỉ diễn đạt lại. Đây đúng là định hướng "rule trong code, LLM giải thích".
2. **Lọc theo thời gian chưa đủ.** Khi lỗi và chậm chỉ cách nhau vài giây, phải xét theo **từng request**: request chậm chạy trong khoảng `[ts - latency_ms, ts]`.
3. **Gộp các khoảng chậm thành một khoảng lớn là sai.** Lỗi nằm giữa hai đợt chậm sẽ bị tính nhầm là "cùng lúc".
4. **Chỉ số có thể đi ngược chất lượng.** v2 bị trừ điểm ở d4 dù trả lời đúng hơn. Vì vậy phải **đọc câu trả lời**, không chỉ nhìn %.
5. **Sửa đáp án sau khi đã thấy kết quả là "dời cột gôn".** Muốn công bằng phải ghi changelog và **chấm lại mọi kết quả cũ theo cùng luật** (`--rescore`).
6. **Mỗi câu chạy 3 lần thì dao động lớn.** Chênh lệch 1 lượt trên 48 (2%) không chứng minh được gì.
7. Muốn đo code cũ mà không mất code mới: `git stash push -- <file>`, đo, rồi `git stash pop`.

### Còn tồn đọng
- [ ] Review code Session 3 (bạn và cô)
- [ ] `ollama rm qwen3:4b` (vẫn chưa làm)
- [ ] Image Docker vẫn là v1. Cần `docker compose up --build -d` rồi kiểm tra, sau đó gắn tag `v2`
- [ ] Có 1 lần d2 bịa "không có thông báo lỗi trong log" dù không đọc log
- [ ] Kịch bản A (lỗi cũ, chậm mới) chưa chạy lại trên code cuối
- [ ] `generate_traffic.py` crash khi in tiếng Việt qua pipe (cp1252)
- [ ] (Tùy chọn) Đổi tên repo "Obsevant"; repo cũ `project11` vẫn còn commit có co-author của Claude (hỏi trước khi force-push)

---

## Session tiếp theo: kế hoạch

| # | Việc | Ai làm |
|---|---|---|
| 0 | Review code Session 3, dọn các mục tồn đọng ở trên | Bạn và cô |
| 1 | **Ôn lại** (bị bỏ qua ở Session 3): 8 câu ở mục 12 của PDF; lần theo một request; các bài tập (a) đảo `classify_error()`, (b) đặt `MAX_STEPS=1`, (c) tự viết test "target sập thì vẫn trả 200", (d) giải thích vì sao `count_errors_during_slow()` phải xét từng request | **Tự làm** |
| 2 | Hoàn thiện v2: chấm câu trả lời tự động cho kịch bản "lỗi rồi chậm"; chạy lại kịch bản A; xử lý d2 bịa thông tin về log; sửa `generate_traffic.py`; `--repeat 5`; build Docker và gắn tag `v2` | Cùng làm |

Các session sau: tự phát hiện bất thường (tác vụ nền kiểm tra theo ngưỡng, xem qua `GET /alerts`), rồi v3 (agent đề xuất hành động, có người duyệt mới chạy).

### Lệnh để bắt đầu lại nhanh
Xem mục "Lệnh khởi động nhanh" ở cuối [handoff.md](handoff.md). File đó có đủ lệnh chạy local, đánh giá và Docker, kèm cách chuẩn bị target trước khi đo.
