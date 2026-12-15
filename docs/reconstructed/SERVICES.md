> BẢN TÁI DỰNG do trợ lý viết từ docs/ARCHITECTURE.md, tests/ACCEPTANCE.md, guides/PHASES.md, vì bản gốc không đọc được. Các con số/tên đánh dấu (giả định) là lựa chọn của nhóm, cần đối chiếu với đặc tả chính thức khi có.

# Danh sách service (tái dựng)

Compose project `vin-day28`, profile: `core` (postgres, minio, minio-init, qdrant), `data` (kafka, connect, airflow, pipeline), `agents` (embed, litellm, mcp-*, research-agent, agent-api, sandbox-runner), `observability` (prometheus, grafana, langfuse-*, clickhouse, redis). Tất cả cổng bind `127.0.0.1`.

| Service | Image | Cổng host | Ghi chú |
|---|---|---|---|
| postgres | pgvector/pgvector:pg16 | 28101 | wal_level=logical; db day28, agent, litellm, airflow, langfuse |
| minio | lab-minio:local (build từ minio/Dockerfile) | 28102 API, 28103 console | bucket: lake, docs, checkpoints (giả định) |
| minio-init | lab-minio:local | — | one-shot, tạo bucket |
| qdrant | qdrant/qdrant:v1.12.4 | 28104 | có api-key |
| embed | nhóm build (FastAPI + sentence-transformers) | nội bộ | thay vllm-embedding (không chạy được trên macOS ARM). Endpoint OpenAI-compatible /v1/embeddings, model paraphrase-multilingual-MiniLM-L12-v2, 384 chiều |
| litellm | ghcr.io/berriai/litellm:main-stable | 28105 | alias llm -> deepseek/deepseek-chat; alias embed -> embed:8000 |
| kafka | apache/kafka (KRaft, 1 broker) | 28106 | |
| connect | debezium/connect | 28107 | Debezium Postgres connector |
| airflow | apache/airflow | 28108 | DAG bronze..publish mỗi phút; DAG docs mỗi 10 phút |
| pipeline | nhóm viết (FastAPI) | 28109 | bước idempotent: bronze, silver, contract, gold, publish |
| mcp-data | nhóm viết | 28110 | read_crm, read_erp, query_gold, get_lineage, describe_dataset |
| mcp-knowledge | nhóm viết | 28111 | search_documents |
| mcp-actions | nhóm viết | 28112 | create_credit_request (idempotent) |
| research-agent | nhóm viết (A2A) | 28114 | agent card công khai |
| agent-api | nhóm viết (LangChain/LangGraph) | 28113 | POST /chat, checkpoint trong Postgres |
| sandbox-runner | nhóm viết | 28115 | run_python, không mạng |
| prometheus | prom/prometheus | nội bộ | scrape /metrics, SLO rule |
| grafana | grafana/grafana | 28116 | >= 12 panel |
| langfuse-web / langfuse-worker | langfuse/langfuse | nội bộ | trace |
| clickhouse, redis | — | nội bộ | phụ thuộc Langfuse |

Số container dài hạn: 22 (theo ARCHITECTURE). Ghi chú: `minio-init` là một lần chạy nên không tính.
