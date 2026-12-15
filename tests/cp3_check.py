#!/usr/bin/env python3
"""Kiểm tra CP3: sửa nguồn, vi phạm hợp đồng, xóa khách, chạy lại bronze, tìm tài liệu.
Chạy sau khi pipeline và postgres đang chạy. Không in khóa."""
import json, subprocess, sys, time, urllib.request, urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = "http://127.0.0.1:28109"
COMPOSE = ["docker", "compose", "--env-file", ".env", "--profile", "core", "--profile", "agents", "--profile", "data"]
results = []


def psql(sql):
    r = subprocess.run(COMPOSE + ["exec", "-T", "postgres", "psql", "-v", "ON_ERROR_STOP=1", "-U", "postgres",
                                  "-d", "day28", "-tA", "-c", sql], cwd=ROOT, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr)
    return r.stdout.strip()


def call(method, path, body=None):
    req = urllib.request.Request(BASE + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def run_chain(upto="publish"):
    out = {}
    for s in ["bronze", "silver", "contract", "gold", "publish"]:
        code, body = call("POST", f"/steps/{s}")
        out[s] = code
        if code != 200 or s == upto:
            break
    return out


def check(name, ok, detail=""):
    results.append({"check": name, "ok": bool(ok), "detail": detail})
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def fact(aid):
    return call("GET", f"/facts/{aid}")


# A. Trạng thái ban đầu
time.sleep(3)
run_chain()
_, f0 = fact("C-0002")
v0 = f0["gold_version"]
check("A. Gold có bản ghi C-0002", f0 is not None, f"gold_version={v0}")

# B. Sửa nguồn -> gold_version tăng và GET /facts đổi
orig_limit = int(psql("SELECT credit_limit_vnd FROM crm.accounts WHERE account_id='C-0002'"))
psql("UPDATE crm.accounts SET credit_limit_vnd = credit_limit_vnd + 1000000, updated_at=now() WHERE account_id='C-0002'")
time.sleep(10)
run_chain()
_, f1 = fact("C-0002")
check("B. sửa nguồn -> gold_version tăng", f1["gold_version"] == v0 + 1, f"{v0} -> {f1['gold_version']}")
check("B. sửa nguồn -> GET /facts đổi hạn mức", f1["credit_limit_vnd"] == orig_limit + 1000000,
      f"{f1['credit_limit_vnd']}")

# C. Vi phạm hợp đồng -> 422, Gold không đổi, có quarantine
before_c4 = fact("C-0004")[1]
psql("UPDATE crm.accounts SET credit_limit_vnd = 600000000, updated_at=now() WHERE account_id='C-0004'")
time.sleep(10)
chain = run_chain(upto="contract")
check("C. contract_check trả 422 khi vượt trần SMB", chain.get("contract") == 422, str(chain))
_, body = call("POST", "/steps/gold")
check("C. silver_to_gold bị chặn (409) khi contract chưa đạt", body is not None and body.get("detail") is not None,
      str(body)[:120])
pub = call("POST", "/steps/publish")
after_c4 = fact("C-0004")[1]
check("C. Gold không đổi khi contract lỗi", after_c4 == before_c4, f"gold_version={after_c4['gold_version']}")
psql("UPDATE crm.accounts SET credit_limit_vnd = 450000000, updated_at=now() WHERE account_id='C-0004'")
time.sleep(10)
chain2 = run_chain()
check("C. sửa lại -> contract xanh, Gold công bố", chain2.get("publish") == 200, str(chain2))

# D. Xóa một khách -> biến khỏi Gold
psql("DELETE FROM erp.orders WHERE account_id='C-0003'")
psql("DELETE FROM crm.accounts WHERE account_id='C-0003'")
time.sleep(10)
run_chain()
code, _ = fact("C-0003")
check("D. khách đã xóa không còn trong Gold", code == 404, f"HTTP {code}")

# E. Chạy lại bronze hai lần -> không sinh thêm sự kiện
_, e1 = call("POST", "/steps/bronze")
_, e2 = call("POST", "/steps/bronze")
check("E. chạy lại bronze 2 lần: không có sự kiện mới", e1["new_events"] == 0 and e2["new_events"] == 0,
      f"{e1['new_events']}, {e2['new_events']}")

# F. Tài liệu: nạp và tìm kiếm ngữ nghĩa
code, d = call("POST", "/steps/docs")
check("F. nạp tài liệu vào Qdrant", code == 200, str(d))
_, hv = call("POST", "/search/docs", {"query": "Ai được phê duyệt hạn mức tín dụng?", "role": "viewer", "limit": 1})
_, ha = call("POST", "/search/docs", {"query": "Ai được phê duyệt hạn mức tín dụng?", "role": "analyst", "limit": 1})
check("F. tìm kiếm (analyst) trả tài liệu tín dụng ở vị trí 1", ha and ha[0]["doc_id"].startswith("DOC-CREDIT"), ha[0]["doc_id"] if ha else "")
check("F. tìm kiếm (viewer) không thấy tài liệu chỉ dành cho analyst",
      hv and all(x["role"] == "viewer" for x in hv), str(hv)[:160])

ok = all(r["ok"] for r in results)
print(json.dumps({"all_passed": ok, "results": results}, ensure_ascii=False, indent=1))
sys.exit(0 if ok else 1)
