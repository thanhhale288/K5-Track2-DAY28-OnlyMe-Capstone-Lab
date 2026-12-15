#!/usr/bin/env python3
"""Sinh dữ liệu mẫu xác định (seed cố định). Chạy hai lần phải ra cùng file. Không phụ thuộc thư viện ngoài."""
import random, sys
from pathlib import Path

rng = random.Random(28)
out = Path(sys.argv[1] if len(sys.argv) > 1 else "db/seed/seed.sql")
REGIONS = ["Hà Nội", "TP.HCM", "Đà Nẵng", "Cần Thơ", "Hải Phòng"]
N_ACC, N_ORD = 200, 2000
lines = ["BEGIN;", "TRUNCATE erp.credit_requests, erp.orders, crm.accounts;"]
accounts = []
for i in range(1, N_ACC + 1):
    aid = f"C-{i:04d}"
    seg = "ENT" if i % 5 == 0 else "SMB"
    limit = rng.randrange(50, 500) * 1_000_000 if seg == "SMB" else rng.randrange(1000, 4500) * 1_000_000
    accounts.append((aid, seg, limit))
    name = f"Khách hàng {i:04d}"
    lines.append(f"INSERT INTO crm.accounts VALUES ('{aid}', '{name}', '{REGIONS[i % len(REGIONS)]}', '{seg}', {limit}, now());")
for j in range(1, N_ORD + 1):
    aid = accounts[rng.randrange(N_ACC)][0]
    amt = rng.randrange(1, 200) * 100_000
    st = rng.choice(["confirmed", "confirmed", "pending", "cancelled"])
    lines.append(f"INSERT INTO erp.orders VALUES ('O-{j:06d}', '{aid}', {amt}, '{st}', now());")
lines.append("COMMIT;")
out.write_text("\n".join(lines) + "\n", encoding="utf-8")
print(f"wrote {out} accounts={N_ACC} orders={N_ORD}")
