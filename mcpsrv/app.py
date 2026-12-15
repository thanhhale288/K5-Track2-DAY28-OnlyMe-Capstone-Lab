"""Ba MCP server (data, knowledge, actions), research-agent (A2A) và gateway, dùng chung một image.
ROLE quyết định service nào chạy: data | knowledge | actions | research | gateway.
Hai lớp phân quyền: gateway kiểm JWT rồi chuyển tiếp; mỗi server kiểm lại JWT và ma trận quyền."""
import hashlib, json, os
import boto3
import jwt
import psycopg
import requests
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

ROLE = os.environ["ROLE"]
JWT_SECRET = os.environ["JWT_SECRET"]
DSN = os.environ.get("DATABASE_URL", "")
S3_ENDPOINT = os.environ.get("S3_ENDPOINT", "")
S3_KEY = os.environ.get("S3_ACCESS_KEY", "")
S3_SECRET = os.environ.get("S3_SECRET_KEY", "")
QDRANT = os.environ.get("QDRANT_URL", "")
QDRANT_KEY = os.environ.get("QDRANT_API_KEY", "")
LITELLM = os.environ.get("LITELLM_URL", "")
LITELLM_KEY = os.environ.get("LITELLM_MASTER_KEY", "")
A2A_TOKEN = os.environ.get("A2A_TOKEN", "")
SERVICE_URLS = {
    "data": os.environ.get("MCP_DATA_URL", ""), "knowledge": os.environ.get("MCP_KNOWLEDGE_URL", ""),
    "actions": os.environ.get("MCP_ACTIONS_URL", ""), "research": os.environ.get("RESEARCH_URL", ""),
}
ALL_ROLES = ("viewer", "analyst")
app = FastAPI(title=f"day28-{ROLE}")


def db():
    return psycopg.connect(DSN, autocommit=True)


def s3():
    return boto3.client("s3", endpoint_url=S3_ENDPOINT, aws_access_key_id=S3_KEY,
                        aws_secret_access_key=S3_SECRET, region_name="us-east-1")


def verify(request):
    h = request.headers.get("authorization", "")
    if not h.startswith("Bearer "):
        return None, JSONResponse({"error": "thiếu token"}, status_code=401)
    try:
        c = jwt.decode(h[7:], JWT_SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None, JSONResponse({"error": "token không hợp lệ"}, status_code=401)
    if c.get("role") not in ALL_ROLES:
        return None, JSONResponse({"error": "vai trò không hợp lệ"}, status_code=401)
    return c, None


# ---------- công cụ ----------
def read_crm(a, c):
    with db() as conn:
        r = conn.execute("SELECT account_id,name,region,segment,credit_limit_vnd FROM crm.accounts WHERE account_id=%s",
                         (a["account_id"],)).fetchone()
    if not r:
        return {"found": False}
    return dict(zip(["account_id", "name", "region", "segment", "credit_limit_vnd"], r), found=True)


def read_erp(a, c):
    with db() as conn:
        orders = conn.execute("SELECT order_id,amount_vnd,status FROM erp.orders WHERE account_id=%s "
                              "ORDER BY order_id LIMIT 50", (a["account_id"],)).fetchall()
        reqs = conn.execute("SELECT request_id,amount_vnd,status FROM erp.credit_requests WHERE account_id=%s "
                            "ORDER BY request_id", (a["account_id"],)).fetchall()
    return {"orders": [dict(zip(["order_id", "amount_vnd", "status"], o)) for o in orders],
            "credit_requests": [dict(zip(["request_id", "amount_vnd", "status"], r)) for r in reqs]}


def query_gold(a, c):
    with db() as conn:
        r = conn.execute("SELECT account_id,name,region,credit_limit_vnd,revenue_confirmed_vnd,order_count,gold_version "
                         "FROM serving.account_features WHERE account_id=%s", (a["account_id"],)).fetchone()
    if not r:
        return {"found": False}
    return dict(zip(["account_id", "name", "region", "credit_limit_vnd", "revenue_confirmed_vnd", "order_count",
                     "gold_version"], r), found=True)


def get_lineage(a, c):
    cl = s3()
    m = json.loads(cl.get_object(Bucket="lake", Key="manifests/latest.json")["Body"].read())
    lin = json.loads(cl.get_object(Bucket="lake", Key=f"lineage/v{m['gold_version']}.json")["Body"].read())
    return {"manifest": m, "lineage": lin}


def describe_dataset(a, c):
    return {"datasets": {
        "crm.accounts": "Khách hàng (nguồn CRM): account_id, name, region, segment, credit_limit_vnd",
        "erp.orders": "Đơn hàng (nguồn ERP): order_id, account_id, amount_vnd, status",
        "erp.credit_requests": "Yêu cầu nâng hạn mức: request_id, account_id, amount_vnd, status",
        "serving.account_features": "Gold đã công bố: account_id, credit_limit_vnd, revenue_confirmed_vnd, gold_version",
    }}


def search_documents(a, c):
    q = requests.post(f"{LITELLM}/v1/embeddings", json={"model": "embed", "input": [a["query"]]},
                      headers={"Authorization": f"Bearer {LITELLM_KEY}"}, timeout=60)
    q.raise_for_status()
    roles = ["viewer", "analyst"] if c["role"] == "analyst" else ["viewer"]
    r = requests.post(f"{QDRANT}/collections/docs/points/search", headers={"api-key": QDRANT_KEY},
                      json={"vector": q.json()["data"][0]["embedding"], "limit": int(a.get("limit", 3)),
                            "with_payload": True, "filter": {"must": [{"key": "role", "match": {"any": roles}}]}},
                      timeout=30)
    r.raise_for_status()
    return [{"doc_id": p["payload"]["doc_id"], "title": p["payload"]["title"], "text": p["payload"]["text"],
             "score": p["score"]} for p in r.json()["result"]]


def create_credit_request(a, c):
    with db() as conn:
        with conn.transaction():
            ex = conn.execute("SELECT request_id,status FROM erp.credit_requests WHERE idempotency_key=%s",
                              (a["idempotency_key"],)).fetchone()
            if ex:
                return {"request_id": ex[0], "status": ex[1], "created": False}
            rid = conn.execute("SELECT 'R-' || nextval('erp.credit_request_seq')").fetchone()[0]
            conn.execute("INSERT INTO erp.credit_requests(request_id,account_id,amount_vnd,reason,status,"
                         "idempotency_key,requested_by) VALUES (%s,%s,%s,%s,'pending_approval',%s,%s)",
                         (rid, a["account_id"], int(a["amount_vnd"]), a["reason"], a["idempotency_key"], c["sub"]))
    return {"request_id": rid, "status": "pending_approval", "created": True}


def approve_credit_request(a, c):
    with db() as conn:
        r = conn.execute("SELECT requested_by,status FROM erp.credit_requests WHERE request_id=%s",
                         (a["request_id"],)).fetchone()
        if not r:
            return {"error": "không có yêu cầu", "_status": 404}
        if r[0] == c["sub"]:
            return {"error": "người duyệt phải khác người tạo", "_status": 403}
        if r[1] != "pending_approval":
            return {"request_id": a["request_id"], "status": r[1], "changed": False}
        conn.execute("UPDATE erp.credit_requests SET status='submitted', approved_by=%s WHERE request_id=%s",
                     (c["sub"], a["request_id"]))
    return {"request_id": a["request_id"], "status": "submitted", "changed": True}


def ask_research_agent(a, c):
    return research_task(a["question"])


# tool -> (server, roles được phép, hàm)
TOOLS = {
    "read_crm": ("data", ALL_ROLES, read_crm),
    "read_erp": ("data", ("analyst",), read_erp),
    "query_gold": ("data", ALL_ROLES, query_gold),
    "get_lineage": ("data", ALL_ROLES, get_lineage),
    "describe_dataset": ("data", ALL_ROLES, describe_dataset),
    "search_documents": ("knowledge", ALL_ROLES, search_documents),
    "create_credit_request": ("actions", ("analyst",), create_credit_request),
    "approve_credit_request": ("actions", ("analyst",), approve_credit_request),
    "ask_research_agent": ("research", ALL_ROLES, ask_research_agent),
}
SCHEMAS = {
    "read_crm": {"account_id": "string"}, "read_erp": {"account_id": "string"},
    "query_gold": {"account_id": "string"}, "get_lineage": {}, "describe_dataset": {},
    "search_documents": {"query": "string", "limit": "integer"},
    "create_credit_request": {"account_id": "string", "amount_vnd": "integer", "reason": "string",
                              "idempotency_key": "string"},
    "approve_credit_request": {"request_id": "string"}, "ask_research_agent": {"question": "string"},
}


def rpc_result(req_id, result=None, error=None, status=200):
    body = {"jsonrpc": "2.0", "id": req_id}
    body.update({"error": error} if error else {"result": result})
    return JSONResponse(body, status_code=status)


def tools_for(server):
    return [{"name": n, "inputSchema": {"type": "object", "properties": {
        k: {"type": v} for k, v in SCHEMAS[n].items()}}} for n, (s, _, _) in TOOLS.items() if s == server]


@app.post("/mcp")
async def mcp(request: Request):
    claims, err = verify(request)
    if err:
        return err
    body = await request.json()
    rid, method, params = body.get("id"), body.get("method"), body.get("params", {})
    if method == "tools/list":
        return rpc_result(rid, {"tools": tools_for(ROLE)})
    if method != "tools/call":
        return rpc_result(rid, error={"code": -32601, "message": "không hỗ trợ"}, status=400)
    name, args = params.get("name"), params.get("arguments", {})
    if name not in TOOLS or TOOLS[name][0] != ROLE:
        return rpc_result(rid, error={"code": -32602, "message": f"server {ROLE} không có công cụ {name}"}, status=404)
    server, roles, fn = TOOLS[name]
    if claims["role"] not in roles:
        return rpc_result(rid, error={"code": -32003, "message": f"vai trò {claims['role']} không được gọi {name}"},
                          status=403)
    out = fn(args, claims)
    if isinstance(out, dict) and "_status" in out:
        st = out.pop("_status")
        return rpc_result(rid, error={"code": -32000, "message": out["error"]}, status=st)
    return rpc_result(rid, {"content": out})


@app.get("/health")
def health():
    return {"ok": True, "role": ROLE}


# ---------- research-agent (A2A) ----------
def research_task(question):
    roles = ["viewer", "analyst"]
    q = requests.post(f"{LITELLM}/v1/embeddings", json={"model": "embed", "input": [question]},
                      headers={"Authorization": f"Bearer {LITELLM_KEY}"}, timeout=60)
    q.raise_for_status()
    r = requests.post(f"{QDRANT}/collections/docs/points/search", headers={"api-key": QDRANT_KEY},
                      json={"vector": q.json()["data"][0]["embedding"], "limit": 3, "with_payload": True,
                            "filter": {"must": [{"key": "role", "match": {"any": roles}}]}}, timeout=30)
    r.raise_for_status()
    hits = [p["payload"] for p in r.json()["result"]]
    return {"answer_sources": [h["doc_id"] for h in hits],
            "excerpts": [h["text"] for h in hits], "creates_request": False}


if ROLE == "research":
    @app.get("/.well-known/agent.json")
    def agent_card():
        return {"name": "research-agent", "description": "Tìm tài liệu chính sách và trích dẫn (chỉ đọc).",
                "url": "http://research-agent:8000/tasks", "version": "1.0",
                "capabilities": {"streaming": False}, "skills": [{"id": "policy_research", "name": "Tìm chính sách"}],
                "authentication": {"schemes": ["bearer"]}}

    @app.post("/tasks")
    async def tasks(request: Request):
        if request.headers.get("authorization") != f"Bearer {A2A_TOKEN}":
            return JSONResponse({"error": "cần A2A token"}, status_code=401)
        body = await request.json()
        return {"id": hashlib.md5(body.get("question", "").encode()).hexdigest()[:12], "status": "completed",
                "result": research_task(body.get("question", ""))}


if ROLE == "gateway":
    # gateway dùng route riêng; bỏ route /mcp chung để khỏi bị bắt trước
    app.router.routes = [r for r in app.router.routes if not (getattr(r, "path", "") == "/mcp" and r.endpoint.__name__ == "mcp")]

    @app.post("/mcp")
    async def gateway(request: Request):
        claims, err = verify(request)
        if err:
            return err
        body = await request.json()
        auth = request.headers["authorization"]
        if body.get("method") == "tools/list":
            tools = []
            for srv in ["data", "knowledge", "actions", "research"]:
                r = requests.post(f"{SERVICE_URLS[srv]}/mcp", json=body, headers={"Authorization": auth}, timeout=60)
                tools += r.json().get("result", {}).get("tools", [])
            return {"jsonrpc": "2.0", "id": body.get("id"), "result": {"tools": tools}}
        name = body.get("params", {}).get("name")
        if name not in TOOLS:
            return {"jsonrpc": "2.0", "id": body.get("id"),
                    "error": {"code": -32602, "message": f"không có công cụ {name}"}}
        srv = TOOLS[name][0]
        r = requests.post(f"{SERVICE_URLS[srv]}/mcp", json=body, headers={"Authorization": auth}, timeout=120)
        return JSONResponse(r.json(), status_code=r.status_code)
