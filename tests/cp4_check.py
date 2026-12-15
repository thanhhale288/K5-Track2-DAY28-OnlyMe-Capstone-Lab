#!/usr/bin/env python3
"""Kiểm tra CP4: gateway + 3 MCP server + research-agent (A2A). Chạy sau make up. Không in token hay khóa."""
import json, subprocess, sys, sys as _s
from pathlib import Path
import urllib.request, urllib.error
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from mint_token import mint  # noqa: E402

env = {}
for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    if "=" in line and not line.startswith("#"):
        k, v = line.split("=", 1)
        env[k] = v.strip()
SECRET, A2A = env["JWT_SECRET"], env["A2A_TOKEN"]
GW, DATA, ACT, RES = "http://127.0.0.1:28113", "http://127.0.0.1:28110", "http://127.0.0.1:28112", "http://127.0.0.1:28114"
VIEWER = mint("viewer-1", "viewer", SECRET)
AN_A = mint("analyst-a", "analyst", SECRET)
AN_B = mint("analyst-b", "analyst", SECRET)
results = []


def post(url, body, token=None, headers=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = "Bearer " + token
    h.update(headers or {})
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        raw = e.read()
        return e.code, (json.loads(raw) if raw else None)


def get(url):
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, None


def call(url, token, name, args):
    return post(url + "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": name, "arguments": args}}, token)


def psql(sql):
    r = subprocess.run(["docker", "compose", "--env-file", ".env", "--profile", "core", "exec", "-T", "postgres",
                        "psql", "-U", "postgres", "-d", "day28", "-tA", "-c", sql],
                       cwd=ROOT, capture_output=True, text=True)
    return r.stdout.strip()


def check(name, ok, detail=""):
    results.append({"check": name, "ok": bool(ok), "detail": detail})
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


# 1. tools/list qua gateway thấy đủ công cụ
code, body = post(GW + "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, AN_A)
names = sorted(t["name"] for t in body["result"]["tools"]) if code == 200 else []
expected = sorted(["read_crm", "read_erp", "query_gold", "get_lineage", "describe_dataset", "search_documents",
                   "create_credit_request", "approve_credit_request", "ask_research_agent"])
check("1. tools/list qua gateway có đủ công cụ", names == expected, f"{len(names)} công cụ")

# 2. Xác thực hai lớp
code, _ = post(GW + "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
check("2. gateway từ chối khi thiếu token", code == 401, f"HTTP {code}")
code, _ = post(GW + "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, "abc.def.ghi")
check("2. gateway từ chối token giả", code == 401, f"HTTP {code}")
code, _ = post(DATA + "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
check("2. MCP server từ chối khi gọi trực tiếp không token", code == 401, f"HTTP {code}")

# 3. Viewer đọc ERP -> 403 ở cả gateway lẫn MCP trực tiếp
code, _ = call(GW, VIEWER, "read_erp", {"account_id": "C-0001"})
check("3. viewer gọi read_erp qua gateway -> 403", code == 403, f"HTTP {code}")
code, _ = call(DATA, VIEWER, "read_erp", {"account_id": "C-0001"})
check("3. viewer gọi read_erp trực tiếp mcp-data -> 403", code == 403, f"HTTP {code}")
code, body = call(GW, VIEWER, "read_crm", {"account_id": "C-0001"})
check("3. viewer vẫn đọc được CRM", code == 200 and body["result"]["content"]["found"], f"HTTP {code}")

# 4. Viewer không được tạo yêu cầu
before = int(psql("SELECT count(*) FROM erp.credit_requests"))
code, _ = call(GW, VIEWER, "create_credit_request", {"account_id": "C-0001", "amount_vnd": 1000000,
                                                    "reason": "thử", "idempotency_key": "viewer-try-1"})
after = int(psql("SELECT count(*) FROM erp.credit_requests"))
check("4. viewer tạo yêu cầu -> 403, không có dòng mới", code == 403 and after == before, f"HTTP {code}, {before}->{after}")

# 5. Idempotent: cùng key hai lần -> một dòng, cùng mã
key = "cp4-idem-" + str(abs(hash(str(1))) % 100000)
c1, b1 = call(GW, AN_A, "create_credit_request", {"account_id": "C-0002", "amount_vnd": 5000000,
                                                 "reason": "CP4 kiểm tra idempotent", "idempotency_key": key})
c2, b2 = call(GW, AN_A, "create_credit_request", {"account_id": "C-0002", "amount_vnd": 5000000,
                                                 "reason": "CP4 kiểm tra idempotent", "idempotency_key": key})
r1 = b1["result"]["content"]["request_id"]; r2 = b2["result"]["content"]["request_id"]
rows = int(psql(f"SELECT count(*) FROM erp.credit_requests WHERE idempotency_key='{key}'"))
check("5. gọi create_credit_request 2 lần cùng key -> cùng mã và 1 dòng", r1 == r2 and rows == 1, f"{r1}, {r2}, rows={rows}")

# 6. Duyệt: người tạo không tự duyệt; người khác duyệt được
c, b = call(GW, AN_A, "approve_credit_request", {"request_id": r1})
check("6. người tạo tự duyệt -> 403", c == 403, f"HTTP {c}")
c, b = call(GW, AN_B, "approve_credit_request", {"request_id": r1})
st = psql(f"SELECT status FROM erp.credit_requests WHERE request_id='{r1}'")
check("6. analyst khác duyệt -> submitted", c == 200 and st == "submitted", f"status={st}")

# 7. Viewer đọc Gold, lineage, dataset
c, b = call(GW, VIEWER, "query_gold", {"account_id": "C-0002"})
check("7. query_gold trả Gold và gold_version", c == 200 and b["result"]["content"]["found"], str(b["result"]["content"].get("gold_version")) if c == 200 else f"HTTP {c}")
c, b = call(GW, VIEWER, "get_lineage", {})
check("7. get_lineage trả manifest và lineage", c == 200 and "lineage" in b["result"]["content"], f"HTTP {c}")

# 8. Tìm tài liệu theo vai trò
c, bv = call(GW, VIEWER, "search_documents", {"query": "điều kiện nâng hạn mức", "limit": 3})
c2, ba = call(GW, AN_A, "search_documents", {"query": "điều kiện nâng hạn mức", "limit": 3})
vdocs = [d["doc_id"] for d in bv["result"]["content"]] if c == 200 else []
adocs = [d["doc_id"] for d in ba["result"]["content"]] if c2 == 200 else []
check("8. viewer không thấy tài liệu analyst", vdocs and "DOC-CREDIT-02" not in vdocs and "DOC-VENDOR-07" not in vdocs, str(vdocs))
check("8. analyst thấy tài liệu analyst", "DOC-CREDIT-02" in adocs or "DOC-VENDOR-07" in adocs, str(adocs))

# 9. A2A: agent card công khai, tác vụ cần token, không tạo yêu cầu
c, card = get(RES + "/.well-known/agent.json")
check("9. agent card đọc được không cần token", c == 200 and card.get("name") == "research-agent", f"HTTP {c}")
c, _ = post(RES + "/tasks", {"question": "trần hạn mức theo phân khúc"})
check("9. gửi tác vụ không token -> 401", c == 401, f"HTTP {c}")
c, t = post(RES + "/tasks", {"question": "trần hạn mức theo phân khúc"}, headers={"Authorization": "Bearer " + A2A})
res = t.get("result", {}) if c == 200 else {}
check("9. tác vụ A2A có token -> completed, trích tài liệu, không tạo yêu cầu",
      c == 200 and t.get("status") == "completed" and res.get("creates_request") is False and res.get("answer_sources"),
      str(res.get("answer_sources")))
c, b = call(GW, AN_A, "ask_research_agent", {"question": "trần hạn mức theo phân khúc"})
check("9. ask_research_agent qua gateway", c == 200 and b["result"]["content"]["creates_request"] is False, f"HTTP {c}")

ok = all(r["ok"] for r in results)
print(json.dumps({"all_passed": ok, "count": len(results)}))
sys.exit(0 if ok else 1)
