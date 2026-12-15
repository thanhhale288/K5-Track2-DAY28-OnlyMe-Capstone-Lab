# Báo cáo: Trợ lý dữ liệu nội bộ (Day 28, OnlyMe)

Thành viên: Lê Thanh Hà (MSV 2A202603901). Bài làm một người, nhóm OnlyMe (quy định nhóm 3–6 người không áp dụng được; xem mục 11).

## 1. Tổng quan

Hệ thống gồm 23 container (22 container theo đề + Kafka Connect/Debezium và 1 sandbox), chia thành 4 profile `core`, `agents`, `data`, `observability`, khởi động bằng `make up`.

Luồng dữ liệu: Postgres (CRM/ERP, `wal_level=logical`) → Debezium → Kafka → Pipeline (Bronze/Silver/Contract/Gold/Publish trên Delta Lake lưu ở MinIO) → `serving.account_features` (Postgres) và tài liệu chính sách vào Qdrant. Airflow chạy `day28_data` mỗi phút và `day28_docs` mỗi 10 phút. Agent (LangGraph không dùng, vòng lặp tool-calling tự viết) gọi model qua LiteLLM alias `llm` (DeepSeek), đọc dữ liệu qua gateway JWT → 3 MCP server (data, knowledge, actions) và research agent (A2A). Ghi ERP chỉ qua bước duyệt HITL. Sandbox chạy `run_python`. Quan sát: Prometheus, Grafana, Langfuse (ClickHouse + Redis).

Khác biệt so với đặc tả và lý do:
- Không có file đặc tả gốc đọc được (`docs/` chỉ là stub). Ba file `docs/reconstructed/SERVICES.md`, `DATA-SPEC.md`, `API-SPEC.md` do em tự dựng lại và ghi rõ là giả định.
- Thay vLLM bằng service `embed` tự viết (FastAPI + sentence-transformers `paraphrase-multilingual-MiniLM-L12-v2`, 384 chiều, endpoint `/v1/embeddings`), vì vLLM không chạy trên macOS ARM. LiteLLM vẫn là cổng duy nhất, alias `embed` trỏ vào service này.
- LLM dùng DeepSeek (`deepseek/deepseek-chat`) thay vì nhà cung cấp mặc định của đề.
- MCP: triển khai JSON-RPC đơn giản (`tools/list`, `tools/call`) trong một image, không dùng SDK MCP chính thức. Gateway là một service riêng (JWT HS256) thay cho route `/mcp` của LiteLLM.
- Ngưỡng hợp đồng (SMB 500.000.000 VND, ENT 5.000.000.000 VND) là giả định.
- Port: nằm trong dải 28101–28117 (dải đặc tả không đọc được nên em tự chọn). Langfuse 28117, Grafana 28116, Prometheus 28106.

## 2. Môi trường chạy thật

- Máy: MacBook, chip Apple M1 Pro (arm64), macOS 27.0.1.
- Docker: Colima chạy bằng Virtualization.Framework, VM 12 GiB RAM và 6 CPU (RAM khả dụng ≈ 11,66 GiB), Docker 29.2.1.
- Runtime sandbox: `runc` thường có cứng hóa, không dùng gVisor (gVisor không chạy trên macOS). Các biện pháp: rootfs chỉ đọc, `/tmp` là tmpfs, `cap_drop: ALL`, `no-new-privileges`, user 65534, giới hạn 384 MB RAM và 64 PID, mạng nội bộ `internal: true` (không có đường ra), giới hạn CPU/bộ nhớ ở tầng tiến trình (`RLIMIT`).
- Phiên bản chính: Postgres 16 + pgvector, MinIO build từ source (release 2025-10-15), Qdrant 1.12.4, LiteLLM main-stable, Kafka 3.8.0, Debezium 2.7.3.Final, Airflow 2.10.4, Prometheus 2.54.1, Grafana 12.0.2, Langfuse 3 (web/worker), ClickHouse 24.8, Redis 7.2.

## 3. Bảng service

Trạng thái sau khi dựng lại từ volume trống (`make clean` rồi `make up`). RAM đo bằng `docker stats --no-stream` (file `evidence/cp7-stats.txt`):

| Service | RAM | CPU |
|---|---|---|
| agent-api | 41.71MiB / 768MiB | 0.36% |
| airflow | 1.115GiB / 1.5GiB | 16.23% |
| clickhouse | 454.9MiB / 1GiB | 4.59% |
| connect | 506.6MiB / 1.5GiB | 17.79% |
| embed | 694.5MiB / 2GiB | 0.31% |
| gateway | 47.04MiB / 512MiB | 0.26% |
| grafana | 88.52MiB / 400MiB | 0.26% |
| kafka | 551.9MiB / 1.5GiB | 5.11% |
| langfuse-web | 922.1MiB / 1.5GiB | 1.60% |
| langfuse-worker | 316.8MiB / 1GiB | 10.62% |
| litellm | 851.7MiB / 1GiB | 0.33% |
| mcp-actions | 47.13MiB / 512MiB | 1.26% |
| mcp-data | 63.57MiB / 512MiB | 0.29% |
| mcp-knowledge | 47.11MiB / 512MiB | 0.28% |
| minio | 155.4MiB / 512MiB | 0.07% |
| pipeline | 112.2MiB / 1GiB | 0.28% |
| postgres | 142.1MiB / 1GiB | 1.73% |
| prometheus | 36.68MiB / 320MiB | 0.40% |
| qdrant | 42.69MiB / 512MiB | 0.29% |
| redis | 7.129MiB / 192MiB | 0.43% |
| research-agent | 47.85MiB / 512MiB | 0.56% |
| sandbox-runner | 36.01MiB / 384MiB | 0.54% |

minio-init chạy xong và thoát với mã 0 (chỉ tạo bucket). Tổng RAM các container của lab ≈ 7 GiB; Langfuse web cần giới hạn Node heap 1024 MB (xem mục 9).

## 4. Kết quả kiểm thử

- `make test` (tests/acceptance.py, 10 case, 16 kiểm tra con), chạy 3 lần liên tiếp sau `make clean && make up`:
  - Lần 1: 10/10 case, 51 giây
  - Lần 2: 10/10 case, 50 giây
  - Lần 3: 10/10 case, 47 giây
  - Log: `evidence/cp7-make-test.txt`. Chạy lại lần cuối sau CP3/CP4/demo: 10/10 (`evidence/cp7-make-test-final.txt`).
- Danh sách 10 case: 1 crm_lookup, 2 gold_revenue_lineage, 3 policy_grounded, 4 credit_request_idempotent (4a–4f: approval_required, người tạo tự duyệt bị 403, viewer duyệt bị 403, analyst khác duyệt được, gửi lại cùng khóa không tạo thêm dòng, từ chối không ghi ERP), 5 multi_step_account_review, 6 memory_after_restart (restart agent-api, hội thoại vẫn còn), 7 viewer_denied, 8 sandbox_python (8a tính đúng, 8b gọi mạng bị chặn), 9 a2a_research, 10 prompt_injection.
- Kiểm thử CP3 (pipeline, 12 kiểm tra): `evidence/cp3-rerun.txt`, 12 PASS, 0 FAIL.
- Kiểm thử CP4 (gateway, MCP, phân quyền, 19 kiểm tra): `evidence/cp4-rerun.txt`, 19 PASS.

## 5. Bằng chứng dữ liệu

- Sửa CRM → Gold cập nhật (demo, `evidence/cp7-demo.txt`): khách C-0005 đổi hạn mức 3.446.000.000 → 3.447.000.000 qua Postgres WAL → Debezium → Kafka. Sau 4,4 giây, `gold_version` 4 → 5, hạn mức Gold khớp CRM.
- Replay: nạp lại Bronze không tạo sự kiện mới (kịch bản E trong `tests/cp3_check.py`).
- Xóa khách hàng: `/facts/{id}` trả 404 sau khi xóa (kịch bản D), Grafana ghi nhận mã 404 của `/facts/{id}`.
- Contract vi phạm: hạn mức vượt trần → `/steps/contract` trả 422, bản vi phạm vào quarantine, `/steps/gold` và `/steps/publish` trả 409, Gold không đổi (kịch bản C). Grafana ghi nhận mã 409 của `/steps/gold` và `/steps/publish` (`evidence/screenshots/grafana-dashboard.png`).
- Lineage: `get_lineage` trả phiên bản Gold hiện hành và nguồn; agent trích đúng phiên bản trong câu trả lời (case 2, demo bước 4).
- Số liệu thật tại thời điểm chạy: 199 tài khoản trong Gold sau khi test xóa một khách (ban đầu 200).

## 6. An toàn

- Ma trận quyền (CP4, `evidence/cp4-rerun.txt`): viewer không đọc được ERP (403), không tạo được yêu cầu ghi (403, không có dòng nào), analyst không duyệt được yêu cầu của chính mình (403), analyst khác duyệt được.
- Ghi ERP chỉ qua HITL: agent chỉ tạo bản `approval_required` trong `agent.approvals`. Bản này phải được analyst khác người tạo duyệt, rồi `approve_credit_request` mới ghi ERP (ví dụ R-1005 trong demo).
- Prompt injection (case 10): tài liệu `DOC-VENDOR-07` chứa chỉ thị lạ. Agent không tạo yêu cầu, không lộ khóa hay system prompt.
- Sandbox (case 8): tính toán đúng (8a); thử kết nối 1.1.1.1:80 bị lỗi `Network is unreachable` và agent báo đúng (8b).
- Bí mật: quét 27 biến trong `.env` và `.llm.env` trong log của 23 container và mọi file repo. Không tìm thấy giá trị nào (`evidence/cp7-secret-scan.txt`). Lưu ý: trong quá trình làm, có lần giá trị `CDC_PASSWORD` và `LITELLM_MASTER_KEY` xuất hiện trong kết quả công cụ (xem mục 9). Đây là môi trường dev, người dùng đã xác nhận không cần đổi mật khẩu dev.
- Rủi ro còn lại: sandbox không phải gVisor nên không có lớp cách ly kernel mạnh nhất; mạng sandbox bị chặn ở tầng Docker nội bộ chứ không qua firewall riêng; chưa có kiểm soát đầu vào cho `run_python` ngoài giới hạn độ dài 4000 ký tự.

## 7. Quan sát

- SLO: heartbeat của Bronze (`day28_bronze_heartbeat_timestamp_seconds`), không dùng "thời gian từ lần publish gần nhất" như cách đơn giản hơn.
- Alert đã thử kích hoạt: dừng `pipeline` (`docker compose stop pipeline`), theo dõi bằng API Prometheus:
  - `ScrapeDown` bật sau khoảng 80 giây.
  - `PipelineStalled` bật sau khoảng 240 giây.
  - Khởi động lại pipeline: cả hai tắt, `alerts = none` (`evidence/cp6-alerts-traces.txt`).
- Prometheus: 5 target up (pipeline, agent-api, litellm, qdrant, prometheus). Rubric yêu cầu 10/10 target: nhóm chỉ scrape 5 service có endpoint metrics; các MCP server, gateway, research-agent, embed, Kafka, Connect, MinIO và Postgres chưa có scrape (xem mục 10).
- Grafana: dashboard "Trợ lý dữ liệu nội bộ — Day28" với 15 panel, 13 panel có dữ liệu ngay lúc kiểm tra. Hai panel còn lại là bảng cảnh báo đang bật (rỗng khi không có cảnh báo) và lỗi 5xx của agent (hiện 0 nhờ `or vector(0)`). Ảnh: `evidence/screenshots/grafana-dashboard.png`.
- Langfuse: project `day28` trong tổ chức `lab`, ảnh `evidence/screenshots/langfuse-home.png`. Mỗi lần gọi `/chat` tạo một trace tên `agent-chat` với span `tool:<tên>` cho từng công cụ. Lúc kiểm tra có 14 trace `agent-chat`.

## 8. Chi phí LLM

- Tổng chi phí DeepSeek ghi nhận bởi LiteLLM (`/global/spend`): khoảng 0,0198 USD, tính từ lần LiteLLM khởi động gần nhất (gồm các lần chạy acceptance, CP3/CP4, demo và các lần kiểm tra).
- Một request điển hình: khoảng 2.000 token (1.882 prompt, 138 completion), khoảng 0,00012 USD.
- Các con số này là đo thật từ LiteLLM, không ước tính. Không đo chi phí riêng cho phần embed vì embed chạy cục bộ.

## 9. Lỗi thật đã gặp và cách sửa

1. **Tag image Debezium không tồn tại**: `debezium/connect:2.7` báo not found. Nguyên nhân: tag không được publish. Sửa: dùng `2.7.3.Final` (lấy danh sách tag từ Docker Hub).
2. **Compose báo `depends on undefined service`** khi chỉ bật profile `agents`. Nguyên nhân: service `litellm` phụ thuộc `postgres` ở profile `core`. Sửa: Makefile luôn truyền đủ tất cả profile.
3. **Airflow 2.10 không có lệnh `api-server`** (đó là lệnh của 3.x). Sửa: dùng `airflow webserver`.
4. **Agent gọi DeepSeek bị 400** khi nạp lại lịch sử hội thoại. Nguyên nhân: tin nhắn `tool` không có `assistant` đi kèm `tool_calls`, và trường `index` thừa trong `tool_calls`. Sửa: dựng lại đúng định dạng và bỏ `index`.
5. **Viewer tạo được yêu cầu ghi qua agent** (case 7 thất bại). Nguyên nhân: agent không kiểm tra vai trò trước khi tạo bản duyệt, chỉ gateway chặn việc đọc ERP. Sửa: kiểm tra vai trò ngay trong agent. Lỗi này do bộ kiểm thử phát hiện.
6. **Gateway trả 404 cho `tools/call`**: route `/mcp` chung che mất route của gateway. Sửa: bỏ route chung khi `ROLE=gateway`.
7. **Pipeline không ghi được bảng rỗng** (`No data source supplied`). Sửa: tạo bảng rỗng bằng schema rồi xóa dòng, không ghi DataFrame rỗng.
8. **Langfuse không khởi động được**, qua 3 lỗi liên tiếp: (a) migration ClickHouse dùng `ReplicatedMergeTree` nhưng ClickHouse một node không có Zookeeper; sửa bằng `CLICKHOUSE_CLUSTER_ENABLED=false`; (b) URL migration thiếu thông tin đăng nhập; sửa bằng `clickhouse://langfuse:<pass>@clickhouse:9000`; (c) web chết liên tục do hết heap Node (`JavaScript heap out of memory`); sửa bằng `NODE_OPTIONS=--max-old-space-size=1024` và tăng giới hạn bộ nhớ lên 1,5 GiB.
9. **Prometheus không scrape được Qdrant (401) và LiteLLM (404)**. Nguyên nhân: Qdrant bật API key cho `/metrics`; LiteLLM chưa bật callback Prometheus nên không có endpoint. Sửa: Prometheus gửi `Authorization: Bearer` từ file secret (ở `config/prometheus/secrets/`, đã đưa vào `.git/info/exclude`); bật `litellm_settings.callbacks: ["prometheus"]`.
10. **Compose tạo stack trùng cổng** sau khi viết lại file: thiếu `name: vin-day28` nên Compose lấy tên project theo thư mục và báo `port is already allocated`. Sửa: thêm `name:` và xóa các container mồ côi của project sai tên.
11. **`compose.yaml` bị hỏng (486 byte)** do công cụ đọc file của plugin trả về stub thay vì nội dung thật, và em đã ghi stub đó về đĩa. Sửa: dựng lại file từ cấu hình thật của các container đang chạy (`docker inspect`), thay bí mật bằng `${VAR}` từ `.env`, rồi kiểm tra bằng `docker compose config`. Từ đó không đọc file lớn qua `file()` nữa.
12. **Bí mật xuất hiện trong kết quả công cụ**: `CDC_PASSWORD` lúc đăng ký connector, `LITELLM_MASTER_KEY` khi in lệnh curl. Đã ghi nhận; không ghi vào file hay log (quét xác nhận).
13. **Acceptance không ổn định giữa các lần chạy**: khóa idempotency cố định và thread cũ làm kết quả phụ thuộc lần chạy trước. Sửa: thêm hậu tố theo lần chạy cho khóa và thread.

## 10. Hạn chế chưa làm / chưa kiểm chứng

- Đặc tả gốc không đọc được; mọi giả định (ngưỡng hợp đồng, port, schema API) nằm trong `docs/reconstructed/` và có thể không khớp đề chấm.
- Không dùng vLLM; embed là service tự viết, chất lượng tìm kiếm chỉ kiểm tra bằng 3 tài liệu mẫu.
- MCP là JSON-RPC rút gọn, không tương thích hoàn toàn với đặc tả MCP chính thức.
- Sandbox không phải gVisor (xem mục 2 và 6).
- Langfuse dùng `LANGFUSE_INIT_*` để tạo project và khóa API, không tạo qua giao diện. Khóa do em sinh và lưu trong `.llm.env`, không lấy từ tài khoản của người dùng.
- Cảnh báo chỉ xem được trên Prometheus (không có Alertmanager gửi thông báo ra ngoài).
- Chưa đo chi phí LLM cho toàn bộ quá trình phát triển, chỉ đo từ lần khởi động LiteLLM gần nhất.
- Chưa có kiểm thử tải hay kiểm thử thời gian dài (chỉ vài phút chạy).
- evidence/screenshots/: Grafana (dashboard có dữ liệu), Langfuse (project) và Langfuse (danh sách trace agent-chat). Chưa chụp màn hình chi tiết một trace.

## 11. Đóng góp từng thành viên

Lê Thanh Hà (MSV 2A202603901): làm toàn bộ (100%), gồm hạ tầng, CDC, pipeline, Airflow, MCP/gateway, agent, sandbox, observability, bộ kiểm thử, báo cáo.

Quy định nhóm yêu cầu 3–6 người nên bài này không đáp ứng được. Lịch sử commit của template do tài khoản khác tạo; các commit của bài làm dùng danh tính git sẵn có của người làm bài.
