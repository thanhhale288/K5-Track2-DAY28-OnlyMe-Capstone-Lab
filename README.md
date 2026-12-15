# OnlyMe · Capstone Day 28 — Trợ lý dữ liệu nội bộ

Nhóm OnlyMe. Bài làm một người: Lê Thanh Hà (MSV 2A202603901). Xem `TEAM.md`.

## Chạy từ máy trống

```bash
python3 scripts/make_env.py      # tạo .env và .llm.env (bí mật sinh ngẫu nhiên, không ghi đè)
# mở .llm.env, điền DEEPSEEK_API_KEY (hoặc khóa nhà cung cấp khác và đổi LLM_MODEL trong .env)
make up                          # build và chạy 23 container; bootstrap nạp schema, seed, connector, Gold, tài liệu
make test                        # 10 case chấp nhận (tests/acceptance.py)
make ps                          # trạng thái container
make down                        # dừng, giữ volume
make clean                       # dừng và xóa volume (dựng lại từ đầu)
```

Yêu cầu: Docker (đã kiểm trên macOS Apple M1 Pro, Colima 12 GiB RAM, 6 CPU), Python 3.

## Bảng cổng (chỉ bind 127.0.0.1)

| Cổng | Service | Ghi chú |
|---|---|---|
| 28101 | postgres | pgvector, wal_level=logical |
| 28102 / 28103 | minio / console | bucket lake, docs, checkpoints, langfuse |
| 28104 | qdrant | API key |
| 28105 | litellm | gateway model, alias llm và embed |
| 28106 | prometheus | scrape, alert PipelineStalled và ScrapeDown |
| 28107 | connect | Kafka Connect REST (Debezium) |
| 28108 | airflow | DAG day28_data, day28_docs |
| 28109 | pipeline | Bronze/Silver/Contract/Gold/Publish, docs, search |
| 28110 / 28111 / 28112 | mcp-data / mcp-knowledge / mcp-actions | MCP JSON-RPC, JWT |
| 28113 | gateway | JWT, định tuyến tới MCP và research |
| 28114 | research-agent | A2A (/.well-known/agent.json, /tasks) |
| 28115 | agent-api | /chat, /approvals/{id}, /metrics |
| 28116 | grafana | dashboard Trợ lý dữ liệu nội bộ — Day28 |
| 28117 | langfuse-web | project day28 |

Kafka, ClickHouse, Redis, sandbox-runner và embed không mở cổng ra máy host.

## Cấu trúc

- `compose.yaml`, `Makefile`, `.env.example`: hạ tầng và cấu hình.
- `db/`: init role/database, schema, seed (sinh bằng `scripts/gen_seed.py`).
- `pipeline/`, `airflow/`, `connect/`, `contracts/`, `data/docs/`: lakehouse, CDC, contract, tài liệu.
- `mcpsrv/`, `agent/`, `sandbox/`, `embed/`: MCP/gateway/A2A, agent-api, sandbox, embedding.
- `config/`: LiteLLM, Prometheus (alert), Grafana (provisioning).
- `tests/`: acceptance (10 case) và kiểm tra CP1–CP4.
- `evidence/`: log thật CP1–CP7, ba lần `make test`, demo. `evidence/screenshots/`: Grafana và Langfuse.
- `submission/REPORT.md`: báo cáo theo mẫu 11 mục.
- `docs/reconstructed/`: đặc tả nhóm tự dựng lại (đặc tả gốc không đọc được).

## Ghi chú

- Ngưỡng hợp đồng (SMB 500.000.000 VND, ENT 5.000.000.000 VND) và các port là giả định, ghi trong `docs/reconstructed/`.
- Thay vLLM bằng service `embed` (sentence-transformers), vì vLLM không chạy trên macOS ARM.
- Langfuse tạo project và khóa API bằng biến `LANGFUSE_INIT_*` từ `.env`/`.llm.env`.

---

# Đề bài gốc (giữ nguyên)

## Capstone Day 28 · Trợ lý dữ liệu nội bộ (repo học viên)

Nhóm 3–6 người dựng lại **toàn bộ** một nền tảng "trợ lý dữ liệu nội bộ" chạy bằng Docker Compose trên laptop, rồi nộp **link repo công khai** lên LMS.

> Repo này **không chứa code chạy được**. Chỉ có đặc tả, pseudo code, hướng dẫn, bộ test chấp nhận (mô tả) và rubric. Compose, Dockerfile, SQL, Python, YAML cấu hình: nhóm tự viết.

## Bài toán

Một nhà phân phối thiết bị văn phòng cần trợ lý trả lời bằng tiếng Việt về khách hàng, đơn hàng, hạn mức tín dụng và chính sách nội bộ; được phép đề xuất **nâng hạn mức** nhưng chỉ ghi vào ERP sau khi người có quyền duyệt. Mọi câu trả lời phải đi qua dữ liệu thật của hệ thống (CRM/ERP -> CDC -> lakehouse Gold), có phân quyền, có vết (trace) và đo được (metrics).

## Hệ thống cần dựng (22 container, ~9 GiB RAM đo thực tế)

```
Postgres(CRM,ERP) --Debezium--> Kafka --> Bronze -> Silver -> [contract] -> Gold -> publish   (Delta trên MinIO, Airflow điều phối)
Tài liệu chính sách --> embed (LiteLLM -> vLLM embedding) --> Qdrant (lọc theo vai trò)
Agent API (FastAPI + LangChain/LangGraph, nhớ hội thoại trong Postgres, duyệt người trước khi ghi)
   -> LiteLLM gateway (alias `llm` -> nhà cung cấp mô hình của nhóm: OpenRouter, OpenAI, Anthropic...) -> 3 MCP server (data / knowledge / actions) -> Postgres, Gold, Qdrant
   -> sandbox-runner (chạy Python lạ, không mạng) ; research-agent (A2A)
Prometheus + Grafana (SLO) ; Langfuse (+ClickHouse, Redis) trace
```

![Tổng quan kiến trúc](assets/diagrams/overview.png)

## Đọc theo thứ tự

1. [guides/00-SETUP-LAPTOP.md](guides/00-SETUP-LAPTOP.md) : máy, Docker, API key mô hình của nhóm, chia vai
2. [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/SERVICES.md](docs/SERVICES.md) : kiến trúc, danh sách service, cổng, phiên bản
3. [docs/DATA-SPEC.md](docs/DATA-SPEC.md), [docs/API-SPEC.md](docs/API-SPEC.md) : dữ liệu và hợp đồng API
4. [guides/PHASES.md](guides/PHASES.md) : 7 chặng với checkpoint tự kiểm
5. [pseudocode/](pseudocode/) : thuật toán từng thành phần (không phải code để chép)
6. [tests/ACCEPTANCE.md](tests/ACCEPTANCE.md) : 10 case chấp nhận + cách giảng viên chấm
7. [RUBRIC.md](RUBRIC.md), [SUBMISSION.md](SUBMISSION.md), [TROUBLESHOOTING.md](TROUBLESHOOTING.md)

## Quy trình làm việc

Một người tạo repo công khai của nhóm từ repo này (Use this template / fork), mời các bạn còn lại. Mỗi vai một nhánh, hợp nhất bằng Pull Request có review chéo (lịch sử commit là bằng chứng đóng góp). Điền [TEAM.md](TEAM.md). Không commit bí mật (`.env`, khóa mô hình): repo công khai, lộ khóa là bị trừ điểm nặng và khóa bị thu hồi.
