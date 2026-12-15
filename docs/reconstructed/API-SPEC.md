> BẢN TÁI DỰNG do trợ lý viết từ docs/ARCHITECTURE.md, tests/ACCEPTANCE.md, guides/PHASES.md, vì bản gốc không đọc được. Các con số/tên đánh dấu (giả định) là lựa chọn của nhóm, cần đối chiếu với đặc tả chính thức khi có.

# API và công cụ (tái dựng)

## Xác thực
- JWT HS256 dùng chung `JWT_SECRET`; claim `sub` (user), `role` (`analyst` | `viewer`), `exp`.
- Mỗi MCP server và gateway kiểm lại JWT (hai lớp).

## Ma trận quyền
| Công cụ | viewer | analyst |
|---|---|---|
| read_crm | ✓ | ✓ |
| query_gold | ✓ | ✓ |
| search_documents | ✓ | ✓ |
| get_lineage | ✓ | ✓ |
| describe_dataset | ✓ | ✓ |
| read_erp | ✗ (403) | ✓ |
| create_credit_request | ✗ (403) | ✓ (ghi, cần duyệt người) |
| run_python | ✓ | ✓ |
| ask_research_agent | ✓ | ✓ |

## MCP
- `tools/list` trên mỗi server; gọi qua `POST /tools/call` và `/mcp` trên LiteLLM (chuyển tiếp JWT).
- create_credit_request: tham số `idempotency_key`; gọi lặp cùng key trả cùng R-số, không tạo dòng mới.

## agent-api
- `POST /chat` {thread_id, message} -> {answer, tool_calls[]}. Cần JWT.
- Khi có thao tác ghi: trả trạng thái `approval_required`; analyst khác người tạo gọi `POST /approvals/{id}` để duyệt.
- Hội thoại lưu theo `thread_id` trong db agent.

## pipeline
- `POST /steps/{bronze|silver|contract|gold|publish}` idempotent.
- `GET /facts/{account_id}` trả bản ghi Gold và `gold_version`.

## research-agent (A2A)
- `GET /.well-known/agent.json` công khai.
- `POST /tasks` cần token `A2A_TOKEN`.

## sandbox-runner
- `POST /run` {code} -> {stdout, runtime, error}. Không mạng, FS chỉ đọc.
