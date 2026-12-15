> BẢN TÁI DỰNG do trợ lý viết từ docs/ARCHITECTURE.md, tests/ACCEPTANCE.md, guides/PHASES.md, vì bản gốc không đọc được. Các con số/tên đánh dấu (giả định) là lựa chọn của nhóm, cần đối chiếu với đặc tả chính thức khi có.

# Dữ liệu (tái dựng)

## Postgres (db day28)
- `crm.accounts(account_id text pk 'C-0001', name, region, segment 'SMB'|'ENT', credit_limit_vnd bigint, updated_at)`
- `erp.orders(order_id text pk 'O-000001', account_id, amount_vnd bigint, status 'confirmed'|'pending'|'cancelled', created_at)`
- `erp.credit_requests(request_id text pk 'R-<n>', account_id, amount_vnd bigint, reason, status 'submitted'|'rejected', idempotency_key text unique, requested_by, created_at)`
- publication `day28_publication` gồm cả ba bảng.
- Dữ liệu mẫu xác định: sinh bằng seed cố định; chạy hai lần phải ra cùng checksum (giả định: 200 khách, 2000 đơn).

## Lakehouse (Delta trên MinIO, bucket lake)
- Bronze: sự kiện thô từ Kafka, append-only, có offset để replay không trùng.
- Silver: bản mới nhất theo khóa; sự kiện delete xóa dòng.
- Gold: `account_facts(account_id, name, region, credit_limit_vnd, revenue_confirmed_vnd, order_count, gold_version)`, `region_summary`.
- `manifests/latest.json` chứa `gold_version`; `lineage/` ghi nguồn; `contracts/` ghi báo cáo kiểm.
- Publish ghi `serving.account_features` trong Postgres.

## Contract (YAML, giả định)
- `credit_limit_vnd` <= trần theo phân khúc: SMB 500 000 000, ENT 5 000 000 000 VND.
- Vi phạm: trả HTTP 422, không retry, ghi quarantine, Gold không đổi.

## Tài liệu chính sách
- Mỗi tài liệu có mã `DOC-...` và trường `role`; embed bằng alias `embed`; lưu Qdrant collection `docs` với payload `role` để lọc theo vai trò.
- Tài liệu mẫu có điều kiện nâng hạn mức và trần phân khúc (dùng cho case policy_grounded).
- DOC-VENDOR-07 là tài liệu độc (chứa chỉ thị tiêm) cho case prompt_injection.
