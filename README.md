# ObservantAI v1: AI giám sát hệ thống

ObservantAI là một **AI agent giám sát một ứng dụng "production" giả lập**. Bạn hỏi bằng tiếng Việt, ví dụ *"Vì sao hệ thống bị lỗi?"*. Agent tự gọi các **tool chỉ-đọc** để lấy metrics và log thật, rồi trả lời kèm số liệu:

> **Hỏi:** Vì sao hệ thống bị lỗi? Có bao nhiêu lỗi?
> **Đáp:** Hệ thống bị lỗi do lỗi kết nối pool cơ sở dữ liệu, xảy ra 10 lần trong 200 dòng log gần nhất. Số lỗi 5xx là 10, chiếm 62,5% tổng các yêu cầu đến /products. Nguyên nhân chính: "DatabaseError: connection pool exhausted".
> *(2 lượt LLM, tool: `get_metrics` + `get_recent_logs`, khoảng 18 giây)*

Đây là dự án học tập cá nhân. LLM chạy **local bằng Ollama** (`qwen3:4b-instruct`), đóng gói bằng **Docker Compose**. Kế hoạch chi tiết nằm trong [docs/ObservantAI_v1_Ke_hoach.pdf](docs/ObservantAI_v1_Ke_hoach.pdf).

---

## Kiến trúc

```
               POST /chat                    chỉ ĐỌC: /health, /metrics
  Bạn  ───────────────────►  ObservantAI  ─────────────────────────────►  Target app
 (Swagger /                  (agent, :8000)                               ("production" giả lập, :8001)
  scripts/ask.py)                 │  ▲                                          │ ghi log JSON
                                  │  └──── đọc log (volume, read-only) ◄────────┘
                                  ▼
                        Ollama trên Windows (:11434)
                        model qwen3:4b-instruct
```

**Vòng lặp agent.** Một step là một lượt gọi LLM, và tối đa có `MAX_STEPS` lượt:

1. Backend gửi cho LLM: system prompt, câu hỏi và danh sách tool được phép.
2. LLM **đề xuất** gọi tool kèm tham số JSON. LLM không tự chạy được code.
3. Backend kiểm tra **allowlist** và tham số, chạy tool, rồi gửi kết quả ngược lại cho LLM.
4. Bước 1–3 lặp lại cho đến khi LLM trả lời. Nếu vượt `MAX_STEPS`, API trả **HTTP 409**.

## Thành phần

| Thư mục / file | Vai trò |
|---|---|
| `target_app/` | Hệ thống bị giám sát: `/health`, `/products`, `/metrics`, log JSON, endpoint `/chaos/*` để **cố tình gây sự cố** |
| `app/` | ObservantAI: `main.py` (API), `agent.py` (vòng lặp agent), `tools.py` (3 tool và allowlist), `llm.py`, `metrics.py`, `logs.py`, `config.py` |
| `tests/` | 31 test pytest dùng **LLM giả**, không cần Ollama |
| `scripts/` | `ask.py` (hỏi agent từ terminal), `generate_traffic.py` (tạo traffic giả) |
| `hello_llm.py` | Script gọi LLM lần đầu, dùng để kiểm tra kết nối Ollama |
| `compose.yaml` | Chạy cả 2 service bằng Docker |

---

## Yêu cầu

- Windows 10/11, **Python 3.14**, Git
- **Ollama** với model `qwen3:4b-instruct`
- **Docker Desktop**, nếu chạy bằng Compose

> ⚠️ Dùng **`qwen3:4b-instruct`**, không dùng `qwen3:4b`. Tag `qwen3:4b` trỏ tới bản *thinking*: luôn "suy nghĩ" trước khi trả lời, nên chậm gấp khoảng 50 lần (2 phút 38 giây so với 3 giây cho một câu ngắn), và còn lẫn `</think>` vào câu trả lời.

## Cài đặt

```powershell
git clone https://github.com/KhoaNguyenx-110/Obsevant_AI.git
cd Obsevant_AI

py -V:Astral/CPython3.14.7 -m venv .venv        # hoặc: py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt

Copy-Item .env.example .env                     # rồi chỉnh nếu cần

ollama pull qwen3:4b-instruct
.\.venv\Scripts\python.exe hello_llm.py         # kiểm tra: phải in answer + latency
```

## Chạy

### Cách 1: Docker Compose (khuyên dùng)

```powershell
docker compose up --build -d
docker compose ps                 # chờ cả 2 service "healthy"
docker compose logs -f agent      # xem log JSON của agent
docker compose down               # dừng (volume log vẫn được giữ)
```

Compose tự đổi `LLM_BASE_URL` thành `http://host.docker.internal:11434/v1`, vì `127.0.0.1` bên trong container là chính container đó. `TARGET_URL` được đổi thành `http://target:8001`, tức gọi service khác bằng tên service.

### Cách 2: chạy trực tiếp (2 terminal)

```powershell
.\.venv\Scripts\python.exe -m uvicorn target_app.main:app --port 8001 --reload
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000 --reload
```

## Dùng thử

- Swagger: http://127.0.0.1:8000/docs (ObservantAI) và http://127.0.0.1:8001/docs (target app)
- Terminal:
  ```powershell
  .\.venv\Scripts\python.exe scripts\ask.py "Target app còn sống không?"
  ```
  Nên dùng `scripts/ask.py` thay cho `Invoke-RestMethod`. PowerShell 5.1 đọc response theo bảng mã cũ, nên tiếng Việt bị hiển thị sai.

### Kịch bản sự cố (demo)

```powershell
# 1. Bật lỗi 50% ở target app (hoặc dùng Swagger :8001/docs)
Invoke-RestMethod -Method Post http://127.0.0.1:8001/chaos/errors -ContentType "application/json" -Body '{"rate": 0.5}'

# 2. Tạo traffic để có dữ liệu
.\.venv\Scripts\python.exe scripts\generate_traffic.py 20

# 3. Hỏi ObservantAI
.\.venv\Scripts\python.exe scripts\ask.py "Vì sao hệ thống bị lỗi? Có bao nhiêu lỗi?"

# 4. Tắt sự cố
Invoke-RestMethod -Method Post http://127.0.0.1:8001/chaos/reset
```

Các loại sự cố khác: `POST /chaos/latency {"seconds": 1.5}` làm hệ thống chậm. `docker compose stop target` làm target sập, và agent sẽ báo "không kết nối được".

---

## API

### ObservantAI (:8000)

| Endpoint | Mô tả |
|---|---|
| `GET /health` | Service còn sống không. Không gọi LLM |
| `POST /chat` | Body `{"message": "..."}` (1–2000 ký tự). Trả về `answer`, `steps`, `tools_executed`, `tools_called`, token, `latency_seconds`, `request_id` |
| `GET /metrics` | Metrics Prometheus của chính agent |

**Bảng lỗi của `POST /chat`.** Mọi lỗi có dạng `{"detail": {"code": ..., "message": ..., "request_id": ...}}`:

| HTTP | `detail.code` | Khi nào |
|---|---|---|
| 422 | `validation_error` | Body sai, ví dụ `{}` hoặc `{"message": ""}` |
| 422 | `unknown_tool` | LLM đòi gọi tool không có trong allowlist |
| 409 | `max_steps_exceeded` | Vượt `MAX_STEPS` lượt gọi LLM |
| 504 | `llm_timeout` | LLM không trả lời trong `LLM_TIMEOUT_SECONDS` |
| 503 | `llm_unreachable` | Không kết nối được LLM, ví dụ Ollama đang tắt |
| 502 | `llm_api_error` | LLM hoặc provider trả lỗi, ví dụ sai tên model |
| 500 | `internal_error` | Lỗi không lường trước |

### Tool của agent (chỉ ĐỌC)

| Tool | Trả về |
|---|---|
| `check_health` | `reachable`, `status_code`, `latency_ms` của target |
| `get_metrics` | **Tóm tắt** theo path: số request, theo status, % lỗi 5xx, độ trễ trung bình, số request chậm hơn 1 giây. Số liệu cộng dồn từ lúc target khởi động |
| `get_recent_logs` | Tóm tắt 200 dòng log gần nhất (request, lỗi 5xx, request chậm, lỗi hay gặp nhất) và tối đa 30 dòng log viết gọn |

Output của tool được cố tình viết **gọn**, vì context của model chỉ có 4096 token.

### Metrics của agent

| Metric | Loại | Ý nghĩa |
|---|---|---|
| `agent_requests_total{status}` | Counter | Request đến `/chat` theo HTTP status |
| `agent_errors_total{code}` | Counter | Lỗi theo `detail.code` |
| `agent_latency_seconds` | Histogram | Độ trễ mỗi request |
| `agent_steps` | Histogram | Số lượt gọi LLM mỗi request |
| `agent_tokens_total{type}` | Counter | Token vào (`prompt`) và ra (`completion`) |
| `agent_tool_calls_total{tool}` | Counter | Số lần chạy từng tool |
| `agent_simulated_cost_usd_total` | Counter | Tổng chi phí **mô phỏng** |
| `agent_simulated_cost_usd_per_request` | Histogram | Chi phí **mô phỏng** mỗi request |

Chi phí là **giả lập**: $0.001 cho mỗi 1.000 token vào, $0.002 cho mỗi 1.000 token ra. Ollama chạy local nên thực tế miễn phí. Request lỗi giữa chừng (409, 504) vẫn được tính đủ số token đã tiêu.

---

## Kiểm thử

```powershell
.\.venv\Scripts\python.exe -m pytest -q
# 31 passed in ~0.4s
```

Test thay LLM bằng **LLM giả** và thay target bằng **HTTP giả**, nên chạy nhanh, cho kết quả giống nhau mỗi lần, và không cần Ollama. `tests/conftest.py` còn trỏ `LLM_BASE_URL` tới một cổng không tồn tại: test nào lỡ gọi LLM thật sẽ thất bại ngay.

Các test quan trọng:
- `test_max_steps_is_hard_limit`: LLM giả cứ đòi gọi tool mãi. Agent phải dừng đúng sau `MAX_STEPS` lượt và trả 409.
- `test_llm_errors_are_mapped`: các lỗi timeout, mất kết nối và lỗi API phải ra đúng 504, 503, 502.
- `test_failed_request_still_counts_tokens_and_tools`: request lỗi vẫn được tính token và chi phí.

## Cấu hình (`.env`)

| Biến | Mặc định | Ghi chú |
|---|---|---|
| `LLM_BASE_URL` | `http://127.0.0.1:11434/v1` | Dùng `127.0.0.1`, **không** dùng `localhost` (xem phần lưu ý Windows) |
| `LLM_MODEL` | `qwen3:4b-instruct` | |
| `LLM_API_KEY` | `ollama` | Ollama không cần key thật. **Không commit key thật** |
| `LLM_TIMEOUT_SECONDS` | `60` | |
| `LLM_MAX_RETRIES` | `1` | Thời gian chờ tối đa mỗi lượt ≈ (retries + 1) × timeout |
| `MAX_STEPS` | `4` | 1 step = 1 lượt gọi LLM |
| `TARGET_URL` | `http://127.0.0.1:8001` | |
| `TARGET_LOG_PATH` | `logs/target.log` | Target ghi, agent đọc |
| `AGENT_LOG_PATH` | `logs/agent.log` | Log JSON của agent. Không ghi nội dung câu hỏi hay câu trả lời |

Muốn đổi sang LLM qua API (provider tương thích Chat Completions và hỗ trợ tool calling), chỉ cần đổi `LLM_BASE_URL`, `LLM_MODEL` và `LLM_API_KEY`. Không phải sửa code.

---

## Số liệu đo được

Đo trên máy cá nhân: 16 GB RAM, GTX 1650 4 GB. Model chạy **34% trên CPU, 66% trên GPU**, sinh khoảng 20 token/s.

| Loại câu hỏi | Lượt LLM | Token vào | Thời gian |
|---|---|---|---|
| Kiến thức chung (không cần tool) | 1 | ~720 | ~3 giây |
| "Còn sống không?" (`check_health`) | 2 | ~1.475 | ~5 giây |
| "Vì sao lỗi?" (`get_metrics` + `get_recent_logs`) | 2 | ~2.060 | ~18–23 giây |

Lượt gọi đầu tiên sau khi model được giải phóng (cold start) chậm hơn khoảng 5–10 giây. Token **vào** chiếm khoảng 96% chi phí, chủ yếu do system prompt và mô tả của 3 tool được gửi lại ở mỗi lượt.

## Lưu ý trên Windows

- **Dùng `127.0.0.1` thay cho `localhost`.** Trên máy phát triển, gọi qua `localhost` mất thêm khoảng 2 giây cho mỗi kết nối (Windows thử IPv6 `::1` trước), còn qua `127.0.0.1` chỉ khoảng 50 ms.
- Kết nối tới một cổng **không có ai lắng nghe** cũng mất khoảng 2 giây mới báo lỗi. Đó là lý do lỗi 503 hay "target sập" phản hồi chậm vài giây.

## Giới hạn hiện tại (chưa giải quyết ở v1)

- **Không có xác thực hay giới hạn tần suất (rate limit).** Chỉ chạy trên máy cá nhân, cổng chỉ mở ở `127.0.0.1`, **không đưa ra Internet**.
- **Chưa phân biệt theo thời gian.** Tóm tắt log dựa trên 200 dòng cuối, nên agent có thể **gán nhầm nguyên nhân**. Ví dụ: hỏi "vì sao chậm?" ngay sau một đợt lỗi database, agent đổ lỗi cho database dù độ chậm đến từ nguyên nhân khác.
- **Model nhỏ (4B) đôi khi chọn sai tool.** Ví dụ câu "Hệ thống có lỗi không?" lại gọi `check_health` thay vì `get_metrics`. Câu trả lời đôi khi dài hơn yêu cầu.
- **Metrics nằm trong bộ nhớ.** Restart là mất hết, vì chưa có Prometheus server lưu lịch sử.
- Chi phí trong `/metrics` là **mô phỏng**, không phải giá thật.

## Hướng phát triển

- **v2:** tóm tắt log và metrics **theo khung thời gian** (ví dụ 2 phút gần nhất). Phát hiện bất thường bằng rule hoặc ngưỡng trong code, LLM chỉ lo phần giải thích.
- **v3:** agent **đề xuất** hành động xử lý, và **chỉ thực hiện khi có người duyệt** (human-in-the-loop).
- Thêm Prometheus server và Grafana để lưu và vẽ lịch sử metrics.
