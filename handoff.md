# Handoff: ObservantAI, sau Session 3 (02/12/2026)

File này giúp bắt đầu session kế tiếp mà không phải đọc lại hội thoại cũ. Nhật ký theo từng session nằm ở [NHAT_KY.md](NHAT_KY.md).

---

## 1. Đích đến

**ObservantAI** là một AI agent giám sát một app "production" giả lập (target app). Người dùng hỏi bằng tiếng Việt, ví dụ "Vì sao hệ thống chậm?". Agent tự gọi các tool chỉ-đọc để lấy health, metrics và log, rồi trả lời bằng số liệu thật, không bịa.

- **Session 2:** xong v1 (tag `v1`).
- **Session 3:** làm bộ đánh giá, rồi làm **v2 tính năng 1**: lọc log theo thời gian, và để code rút ra kết luận "lỗi có gây chậm không" thay cho model. Mục tiêu là agent không còn nhầm tương quan thành nguyên nhân.

PDF "AI Agent v1 trong 12 giờ" chỉ là tài liệu tham khảo. Đây là dự án cá nhân.

Các ràng buộc giữ nguyên:
- LLM chạy local bằng **Ollama `qwen3:4b-instruct`**.
- Tool **chỉ đọc**, không mount `docker.sock`.
- Cổng chỉ mở ở `127.0.0.1`.
- Log không ghi nội dung câu hỏi hay câu trả lời.
- Không commit `.env`.
- Commit **không** có dòng `Co-Authored-By: Claude`.

---

## 2. Hiện trạng

| Hạng mục | Trạng thái |
|---|---|
| Code | v1 + v2 tính năng 1. **44 test pytest pass trong ~0,5 giây**, dùng LLM giả nên không cần Ollama |
| Git | Commit "tiếp tục cải thiện" trên `main`, đã push lên `origin` (xem `git log -1`). Tag `v1` vẫn ở `93de5d5`. **Chưa có tag `v2`** |
| GitHub | https://github.com/KhoaNguyenx-110/Obsevant_AI (tên repo vẫn sai chính tả "Obsevant") |
| Review | Code Session 3 do Claude viết theo yêu cầu. **Chờ bạn và cô giảng viên review** |
| Docker | Image `aiagentic-agent` và `aiagentic-target` vẫn là **code v1**. Muốn chạy v2 bằng Compose thì dùng `docker compose up --build -d` |
| Ollama | Vẫn còn `qwen3:4b` (bản thinking), **chưa xóa** |
| Cách làm việc | Mặc định Claude hướng dẫn, bạn tự gõ code. Khi bạn nói "thực hiện cho tôi" hoặc "bạn code" thì Claude viết code |

**Session 3 đã làm (Bước 2 → 4 của kế hoạch; Bước 0 và 1 bị bỏ qua):**

**Bước 2: bộ đánh giá chọn tool (`evals/`)**
- 16 câu hỏi chia 6 nhóm: `health`, `diagnose`, `metrics`, `logs`, `general`, `overall`.
- Mỗi câu được hỏi 3 lần qua `POST /chat`. Chấm theo **tập** tool đã gọi: không xét thứ tự, gọi trùng tính là 1.
- Mốc ban đầu: **95,8%** (46/48).

**Bước 3: v2, sửa `get_recent_logs`**
- Thêm tham số `minutes` (1–60) để chỉ xét log trong N phút gần nhất.
- Thêm vào phần tóm tắt:
  - `errors_time`, `slow_time`: khoảng thời gian xảy ra lỗi và chậm.
  - `slow_by_status`: status của các request chậm.
  - `errors_5xx_during_slow_requests`: số lỗi xảy ra trong lúc có request chậm đang chạy, xét **từng request riêng**.
  - **`slow_cause_hint`**: kết luận do code rút ra theo luật cố định.
- Sửa lỗi cũ: request 500 chậm trước đây không được đếm là chậm.
- Prompt: gọi `get_recent_logs` với `minutes=10`, và kết luận về nguyên nhân chậm phải theo đúng `slow_cause_hint`.
- Kết quả kịch bản "lỗi rồi chậm":

  | Phiên bản | Đúng |
  |---|---|
  | v1 | 0/3 |
  | v2, chỉ có dữ kiện thời gian | 1/3 |
  | v2, có thêm hint | **5/5** |

**Bước 4: so sánh v2 với mốc**
- Lần chạy đầu ra 91,7%. Lý do: câu d4 chỉ gọi `get_recent_logs` nên bị chấm sai, dù câu trả lời tốt hơn.
- Bộ câu hỏi được nâng lên **v2**: d4 chấp nhận thêm `[get_recent_logs]`.
- Chấm lại cả hai kết quả theo cùng luật mới bằng `--rescore`: **mốc 95,8%, v2 97,9%**.
- Kết luận: chênh lệch chỉ 1 lượt trên 48, nên chưa chứng minh được việc chọn tool tốt hơn. Điều chắc chắn là v2 **không làm xấu đi** việc chọn tool.
- Cái giá: mỗi câu thêm khoảng 4 giây và khoảng 300 prompt token. Riêng câu chẩn đoán tăng từ khoảng 18 lên khoảng 30 giây.

**Giới hạn còn lại:**
- Bộ đánh giá chỉ chấm **tool**, chưa chấm **câu trả lời**. Kịch bản "lỗi rồi chậm" vẫn đang do người đọc và chấm.
- Có 1 lần d2 trên v2 viết "không có thông báo lỗi trong log" dù **không gọi** `get_recent_logs`. Đây là bịa.
- Luật nguyên nhân mới chỉ áp dụng cho câu hỏi về **chậm**.
- Lọc theo thời gian chỉ nằm trong 200 dòng log cuối.
- Giờ trong output của tool là **UTC**.
- `get_metrics` vẫn cộng dồn từ lúc khởi động.
- Kịch bản A (lỗi cũ hơn 10 phút, chậm mới) đúng 3/3 trên một bản code **trung gian**. Chưa chạy lại trên code cuối.
- Mỗi câu chỉ chạy 3 lần, nên kết quả dao động nhiều.

---

## 3. Các file liên quan

| File | Vai trò |
|---|---|
| [app/tools.py](app/tools.py) | 3 tool. Session 3 thêm cho `get_recent_logs`: `minutes`, `parse_ts()`, `time_range()`, `is_slow()`, `count_errors_during_slow()`, `slow_cause_hint()` |
| [app/agent.py](app/agent.py) | `SYSTEM_PROMPT`. Session 3 thêm luật `minutes=10` và luật theo `slow_cause_hint` |
| [app/main.py](app/main.py), [app/llm.py](app/llm.py), [app/config.py](app/config.py), [app/logs.py](app/logs.py), [app/metrics.py](app/metrics.py) | Không đổi so với v1 |
| [target_app/main.py](target_app/main.py) | Không đổi. Lưu ý: request vừa lỗi vừa chậm được ghi là event `request` level error, không phải `slow_request` |
| [evals/cases.json](evals/cases.json) | 16 câu hỏi kèm tập tool được chấp nhận. **`version: 2`**, có `changelog` |
| [evals/run_eval.py](evals/run_eval.py) | Chạy bộ đánh giá. Các tùy chọn: `--repeat`, `--only`, `--label`, `--compare`, `--rescore` (chấm lại kết quả đã lưu, không gọi LLM) |
| [evals/scenario_cause.py](evals/scenario_cause.py) | Dựng kịch bản "lỗi rồi chậm" trên target (đổi trạng thái chaos) rồi hỏi "Vì sao hệ thống chậm?" |
| [evals/results/](evals/results/) | `baseline`, `v2`, các bản `*-cases-v2` (đã chấm lại), `scenario-cause-v1/v2-no-hint/v2`. Có lưu câu trả lời |
| [tests/test_eval.py](tests/test_eval.py) | Test chấm điểm, `compare`, `rescore`, và kiểm tra `cases.json` hợp lệ |
| [tests/test_tools.py](tests/test_tools.py) | Thêm test lọc theo thời gian, lỗi trùng hoặc không trùng thời điểm chậm, luật hint |
| [README.md](README.md) | Thêm các mục: "Đánh giá chọn tool", "Kịch bản lỗi rồi chậm", "So sánh chọn tool: v2 và mốc ban đầu". Bảng tool đã cập nhật |
| [.dockerignore](.dockerignore) | Thêm `evals/` |

---

## 4. Lỗi gặp phải và cách giải quyết (Session 3)

| Lỗi | Nguyên nhân | Cách giải quyết |
|---|---|---|
| Chỉ thêm `minutes` vẫn không tách được lỗi và chậm | Trong kịch bản, lỗi và chậm chỉ cách nhau khoảng 2 giây | Thêm thời điểm vào tóm tắt và đếm lỗi xảy ra trong lúc chậm |
| Gộp mọi request chậm thành một khoảng [sớm nhất, muộn nhất] | Lỗi nằm giữa hai đợt chậm cách xa nhau bị tính nhầm là "cùng lúc" | Xét từng request chậm, khoảng `[ts - latency_ms, ts]` |
| Request 500 chậm không được đếm là chậm | Target ghi loại này là event `request` level error | Thêm `is_slow()` xét cả `latency_ms ≥ 1000` |
| Model 4B đọc đúng "không có lỗi trong lúc chậm" nhưng vẫn kết luận do DB | Model nhỏ yếu ở suy luận nhân quả | **Để code rút ra kết luận** (`slow_cause_hint`), LLM chỉ diễn đạt lại |
| Điểm chọn tool giảm (91,7%) dù câu trả lời tốt hơn | Đáp án của d4 trong bộ câu hỏi đã lỗi thời so với tool mới | Nâng cases lên v2 kèm changelog, rồi `--rescore` mọi kết quả cũ cho công bằng |
| `generate_traffic.py` crash ở dòng in "Tổng kết" khi dùng pipe | Windows dùng cp1252 cho stdout khi bị pipe | Tạm thời đặt `PYTHONIOENCODING=utf-8`. **Chưa sửa trong code** |
| Muốn đo v1 để so sánh trong khi code đã sửa | | `git stash push -- app/agent.py app/tools.py`, khởi động lại agent, đo, rồi `git stash pop` |
| Uvicorn chạy không có `--reload` nên không nạp code mới | | Dừng process đang giữ cổng 8000 (`Get-NetTCPConnection -LocalPort 8000`) rồi khởi động lại |

---

## 5. Việc tiếp theo (Session 4)

**Bước 0: dọn dẹp và review (bạn tự làm)**
- [ ] Bạn và cô review code Session 3: `app/tools.py`, `app/agent.py`, `evals/`, `tests/`
- [ ] `ollama rm qwen3:4b` để giải phóng 2,5 GB (vẫn chưa làm)
- [ ] (Tùy chọn) Đổi tên repo "Obsevant" thành "Observant"
- [ ] (Tùy chọn) Xóa image `python:latest` và container `trusting_wescoff`, nếu đúng là của lab cũ
- Repo cũ `project11` vẫn còn commit có dòng co-author của Claude. Muốn gỡ phải force-push, nên **hỏi trước khi làm**.

**Bước 1: ôn lại (bạn tự làm, bị bỏ qua ở Session 3)**
- Trả lời 8 câu ở mục 12 của PDF.
- Lần theo một request.
- Làm 3 bài tập:
  - (a) Đảo thứ tự trong `classify_error()`.
  - (b) Đặt `MAX_STEPS=1`.
  - (c) Viết test "target sập thì `/chat` vẫn trả 200".
- Thêm bài (d): giải thích vì sao `count_errors_during_slow()` phải xét **từng** request chậm thay vì gộp thành một khoảng.

**Bước 2: hoàn thiện v2**
- Chấm câu trả lời tự động cho kịch bản "lỗi rồi chậm", thay cho chấm tay.
- Chạy lại kịch bản A (lỗi cũ, chậm mới) trên code cuối.
- Xử lý trường hợp d2 bịa "không có lỗi trong log" khi chưa đọc log.
- Sửa `generate_traffic.py`: thêm `sys.stdout.reconfigure(encoding="utf-8")`.
- Cân nhắc chạy `--repeat 5` để giảm dao động.
- `docker compose up --build -d` để kiểm tra v2 trong container, rồi gắn tag `v2`.

**Các session sau**
- Tự phát hiện bất thường: tác vụ nền kiểm tra theo ngưỡng, xem kết quả qua `GET /alerts`.
- v3: agent đề xuất hành động, chỉ chạy khi có người duyệt.

### Lệnh khởi động nhanh
```powershell
# Test (không cần Ollama)
.\.venv\Scripts\python.exe -m pytest -q

# Chạy local (mở Ollama trước)
.\.venv\Scripts\python.exe -m uvicorn target_app.main:app --host 127.0.0.1 --port 8001 --reload
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
.\.venv\Scripts\python.exe scripts\ask.py "Vì sao hệ thống chậm?"

# Đánh giá (cần Ollama, target, agent). Trước khi đo, chuẩn bị target giống lúc đo mốc:
#   lỗi 0.4 x 25 request -> reset -> độ trễ 1.5s x 5 request -> reset -> 10 request
.\.venv\Scripts\python.exe evals\run_eval.py --label <tên> --compare v2-cases-v2
.\.venv\Scripts\python.exe evals\scenario_cause.py --label <tên> --repeat 5
.\.venv\Scripts\python.exe evals\run_eval.py --rescore <tên>     # sau khi sửa cases.json

# Docker (mở Docker Desktop trước; image hiện tại vẫn là v1)
docker compose up --build -d
docker compose down
```
