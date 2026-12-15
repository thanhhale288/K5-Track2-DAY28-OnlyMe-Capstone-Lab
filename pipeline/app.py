"""Pipeline Bronze -> Silver -> Contract -> Gold -> Publish, và nạp tài liệu vào Qdrant.
Mọi bước idempotent: chạy lại không làm trùng dữ liệu. Dữ liệu nằm trong Delta trên MinIO (bucket lake)."""
import hashlib, json, os
from datetime import datetime, timezone

import boto3
import psycopg
import pyarrow as pa
import requests
import yaml
from deltalake import DeltaTable, write_deltalake
from fastapi import FastAPI, HTTPException
from kafka import KafkaConsumer, TopicPartition

KAFKA = os.environ["KAFKA_BOOTSTRAP"]
DSN = os.environ["DATABASE_URL"]
S3_ENDPOINT = os.environ["S3_ENDPOINT"]
S3_KEY = os.environ["S3_ACCESS_KEY"]
S3_SECRET = os.environ["S3_SECRET_KEY"]
QDRANT = os.environ["QDRANT_URL"]
QDRANT_KEY = os.environ["QDRANT_API_KEY"]
LITELLM = os.environ["LITELLM_URL"]
LITELLM_KEY = os.environ["LITELLM_MASTER_KEY"]

LAKE = "s3://lake"
STORAGE = {
    "AWS_ENDPOINT_URL": S3_ENDPOINT, "AWS_ACCESS_KEY_ID": S3_KEY, "AWS_SECRET_ACCESS_KEY": S3_SECRET,
    "AWS_REGION": "us-east-1", "AWS_ALLOW_HTTP": "true", "AWS_S3_ALLOW_UNSAFE_RENAME": "true",
}
s3 = boto3.client("s3", endpoint_url=S3_ENDPOINT, aws_access_key_id=S3_KEY,
                  aws_secret_access_key=S3_SECRET, region_name="us-east-1")
BUCKET = "lake"
TOPICS = {"vin.crm.accounts": "accounts", "vin.erp.orders": "orders", "vin.erp.credit_requests": "credit_requests"}
PK = {"accounts": "account_id", "orders": "order_id", "credit_requests": "request_id"}
SCHEMAS = {
    "accounts": pa.schema([("account_id", pa.string()), ("name", pa.string()), ("region", pa.string()),
                           ("segment", pa.string()), ("credit_limit_vnd", pa.int64()),
                           ("updated_at", pa.string()), ("_source_offset", pa.int64())]),
    "orders": pa.schema([("order_id", pa.string()), ("account_id", pa.string()), ("amount_vnd", pa.int64()),
                         ("status", pa.string()), ("created_at", pa.string()), ("_source_offset", pa.int64())]),
    "credit_requests": pa.schema([("request_id", pa.string()), ("account_id", pa.string()),
                                  ("amount_vnd", pa.int64()), ("reason", pa.string()), ("status", pa.string()),
                                  ("idempotency_key", pa.string()), ("requested_by", pa.string()),
                                  ("created_at", pa.string()), ("_source_offset", pa.int64())]),
}
BRONZE_SCHEMA = pa.schema([("topic", pa.string()), ("table", pa.string()), ("partition", pa.int64()),
                           ("offset", pa.int64()), ("op", pa.string()), ("key", pa.string()),
                           ("ts_ms", pa.int64()), ("payload", pa.string())])
GOLD_FACTS = pa.schema([("account_id", pa.string()), ("name", pa.string()), ("region", pa.string()),
                        ("credit_limit_vnd", pa.int64()), ("revenue_confirmed_vnd", pa.int64()),
                        ("order_count", pa.int64())])
GOLD_REGIONS = pa.schema([("region", pa.string()), ("accounts", pa.int64()), ("revenue_confirmed_vnd", pa.int64())])

app = FastAPI(title="day28-pipeline")


def to_table(rows, schema):
    # deltalake không ghi được bảng 0 batch; bảng rỗng vẫn cần đúng schema
    if not rows:
        return pa.Table.from_batches([pa.RecordBatch.from_arrays([pa.array([], type=f.type) for f in schema], schema=schema)])
    return pa.Table.from_pylist(rows, schema=schema)


def now():
    return datetime.now(timezone.utc).isoformat()


def db():
    return psycopg.connect(DSN, autocommit=True)


def s3_get_json(key):
    try:
        return json.loads(s3.get_object(Bucket=BUCKET, Key=key)["Body"].read())
    except s3.exceptions.NoSuchKey:
        return None


def s3_put_json(key, obj):
    s3.put_object(Bucket=BUCKET, Key=key, Body=json.dumps(obj, ensure_ascii=False, indent=2).encode(),
                  ContentType="application/json")


def read_delta(path):
    try:
        return DeltaTable(f"{LAKE}/{path}", storage_options=STORAGE).to_pyarrow_table().to_pylist()
    except Exception:
        return []


import time as _mtime
from prometheus_client import Counter, Gauge, Histogram, make_asgi_app
BRONZE_HB = Gauge("day28_bronze_heartbeat_timestamp_seconds", "Thời điểm bronze chạy thành công gần nhất")
HTTP_REQS = Counter("day28_http_requests_total", "Số request theo route và mã", ["service", "path", "status"])
HTTP_LAT = Histogram("day28_http_request_seconds", "Độ trễ request", ["service", "path"])
app.mount("/metrics", make_asgi_app())

def _norm(p):
    return "/facts/{id}" if p.startswith("/facts/") else p

@app.middleware("http")
async def _metrics_mw(request, call_next):
    t0 = _mtime.time()
    resp = await call_next(request)
    path = _norm(request.url.path)
    if not path.startswith("/metrics"):
        HTTP_REQS.labels("pipeline", path, str(resp.status_code)).inc()
        HTTP_LAT.labels("pipeline", path).observe(_mtime.time() - t0)
    return resp


@app.get("/health")
def health():
    return {"ok": True}


def _bronze_impl():
    with db() as c:
        state = dict(c.execute("SELECT topic, next_offset FROM serving.pipeline_state").fetchall())
    cons = KafkaConsumer(bootstrap_servers=KAFKA, enable_auto_commit=False, consumer_timeout_ms=3000)
    rows, new_state = [], {}
    for topic, name in TOPICS.items():
        if not cons.partitions_for_topic(topic):
            continue
        tp = TopicPartition(topic, 0)
        cons.assign([tp])
        start = state.get(topic, 0)
        end = cons.end_offsets([tp])[tp]
        cons.seek(tp, start)
        pos = start
        while pos < end:
            batch = cons.poll(timeout_ms=3000, max_records=500).get(tp, [])
            if not batch:
                break
            for r in batch:
                pos = r.offset + 1
                if r.value is None:
                    continue
                p = json.loads(r.value).get("payload", {})
                rec = p.get("after") or p.get("before") or {}
                rows.append({"topic": topic, "table": name, "partition": 0, "offset": r.offset,
                             "op": p.get("op", "c"), "key": str(rec.get(PK[name], "")),
                             "ts_ms": int(p.get("ts_ms") or 0), "payload": json.dumps(rec, ensure_ascii=False)})
        new_state[topic] = pos
        cons.assign([])
    cons.close()
    if rows:
        write_delta(f"{LAKE}/bronze/events", pa.Table.from_pylist(rows, schema=BRONZE_SCHEMA),
                        mode="append", storage_options=STORAGE)
    with db() as c:
        for t, off in new_state.items():
            c.execute("INSERT INTO serving.pipeline_state(topic, next_offset) VALUES (%s,%s) "
                      "ON CONFLICT (topic) DO UPDATE SET next_offset = EXCLUDED.next_offset", (t, off))
    return {"new_events": len(rows), "next_offsets": new_state}


@app.post("/steps/bronze")
def bronze():
    out = _bronze_impl()
    BRONZE_HB.set(_mtime.time())
    return out


@app.post("/steps/silver")
def silver():
    events = read_delta("bronze/events")
    out = {}
    for name in PK:
        latest = {}
        for e in sorted((x for x in events if x["table"] == name), key=lambda x: x["offset"]):
            latest[e["key"]] = e  # bản mới nhất theo khóa; trùng offset được loại tự nhiên
        rows = []
        for e in latest.values():
            if e["op"] == "d":
                continue
            rec = json.loads(e["payload"])
            rec["_source_offset"] = e["offset"]
            rows.append(rec)
        tbl = to_table(rows, schema=SCHEMAS[name])
        write_delta(f"{LAKE}/silver/{name}", tbl, mode="overwrite", storage_options=STORAGE)
        out[name] = len(rows)
    return {"silver_rows": out}


@app.post("/steps/contract")
def contract():
    cfg = yaml.safe_load(open("/srv/contracts/accounts.yaml"))
    caps = cfg["max_credit_limit_by_segment"]
    rows = read_delta("silver/accounts")
    bad = [r for r in rows if r["credit_limit_vnd"] > caps.get(r["segment"], 0)]
    report = {"table": "silver_accounts", "contract": cfg["name"], "checked": len(rows),
              "violations": [r["account_id"] for r in bad], "passed": not bad, "checked_at": now()}
    s3_put_json("contracts/accounts/last_report.json", report)
    if bad:
        q = [{"topic": "silver/accounts", "table": "accounts", "partition": 0, "offset": r["_source_offset"],
              "op": "quarantine", "key": r["account_id"], "ts_ms": 0,
              "payload": json.dumps({**r, "reason": "credit_limit_vnd > cap"}, ensure_ascii=False)} for r in bad]
        write_delta(f"{LAKE}/quarantine/accounts", to_table(q, schema=BRONZE_SCHEMA),
                        mode="append", storage_options=STORAGE)
        raise HTTPException(status_code=422, detail=report)
    return report


@app.post("/steps/gold")
def gold():
    rep = s3_get_json("contracts/accounts/last_report.json")
    if not rep or not rep.get("passed"):
        raise HTTPException(status_code=409, detail="contract chưa đạt, không xây Gold")
    accounts = read_delta("silver/accounts")
    orders = read_delta("silver/orders")
    rev, cnt = {}, {}
    for o in orders:
        if o["status"] == "confirmed":
            rev[o["account_id"]] = rev.get(o["account_id"], 0) + o["amount_vnd"]
            cnt[o["account_id"]] = cnt.get(o["account_id"], 0) + 1
    facts = [{"account_id": a["account_id"], "name": a["name"], "region": a["region"],
              "credit_limit_vnd": a["credit_limit_vnd"], "revenue_confirmed_vnd": rev.get(a["account_id"], 0),
              "order_count": cnt.get(a["account_id"], 0)} for a in accounts]
    regions = {}
    for f in facts:
        r = regions.setdefault(f["region"], {"region": f["region"], "accounts": 0, "revenue_confirmed_vnd": 0})
        r["accounts"] += 1
        r["revenue_confirmed_vnd"] += f["revenue_confirmed_vnd"]
    write_delta(f"{LAKE}/gold/account_facts", to_table(facts, schema=GOLD_FACTS),
                    mode="overwrite", storage_options=STORAGE)
    write_delta(f"{LAKE}/gold/region_summary", to_table(list(regions.values()), schema=GOLD_REGIONS),
                    mode="overwrite", storage_options=STORAGE)
    return {"accounts": len(facts), "regions": len(regions)}


@app.post("/steps/publish")
def publish():
    facts = sorted(read_delta("gold/account_facts"), key=lambda f: f["account_id"])
    if not facts:
        raise HTTPException(status_code=409, detail="Gold rỗng hoặc chưa xây, không công bố")
    digest = hashlib.sha256(json.dumps(facts, sort_keys=True).encode()).hexdigest()
    manifest = s3_get_json("manifests/latest.json") or {"gold_version": 0, "digest": None}
    changed = manifest["digest"] != digest
    version = manifest["gold_version"] + (1 if changed else 0)
    if changed:
        with db() as c:
            with c.transaction():
                ids = [f["account_id"] for f in facts]
                c.execute("DELETE FROM serving.account_features WHERE NOT (account_id = ANY(%s))", (ids,))
                for f in facts:
                    c.execute(
                        "INSERT INTO serving.account_features(account_id,name,region,credit_limit_vnd,"
                        "revenue_confirmed_vnd,order_count,gold_version,published_at) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,now()) ON CONFLICT (account_id) DO UPDATE SET "
                        "name=EXCLUDED.name, region=EXCLUDED.region, credit_limit_vnd=EXCLUDED.credit_limit_vnd, "
                        "revenue_confirmed_vnd=EXCLUDED.revenue_confirmed_vnd, order_count=EXCLUDED.order_count, "
                        "gold_version=EXCLUDED.gold_version, published_at=now()",
                        (f["account_id"], f["name"], f["region"], f["credit_limit_vnd"],
                         f["revenue_confirmed_vnd"], f["order_count"], version))
        s3_put_json(f"manifests/latest.json", {"gold_version": version, "digest": digest, "published_at": now(),
                                               "accounts": len(facts)})
        s3_put_json(f"lineage/v{version}.json", {"gold_version": version,
                                                 "sources": ["bronze/events", "silver/accounts", "silver/orders"],
                                                 "contract": "contracts/accounts/last_report.json"})
    return {"gold_version": version, "changed": changed, "accounts": len(facts)}


@app.get("/facts/{account_id}")
def facts(account_id: str):
    with db() as c:
        row = c.execute("SELECT account_id,name,region,credit_limit_vnd,revenue_confirmed_vnd,order_count,gold_version "
                        "FROM serving.account_features WHERE account_id=%s", (account_id,)).fetchone()
    if not row:
        raise HTTPException(404, "không có trong Gold")
    keys = ["account_id", "name", "region", "credit_limit_vnd", "revenue_confirmed_vnd", "order_count", "gold_version"]
    return dict(zip(keys, row))


def embed(texts):
    r = requests.post(f"{LITELLM}/v1/embeddings", json={"model": "embed", "input": texts},
                      headers={"Authorization": f"Bearer {LITELLM_KEY}"}, timeout=120)
    r.raise_for_status()
    return [d["embedding"] for d in r.json()["data"]]


@app.post("/steps/docs")
def docs():
    items = json.load(open("/srv/data/docs/policies.json", encoding="utf-8"))
    vecs = embed([d["text"] for d in items])
    h = {"api-key": QDRANT_KEY}
    if requests.get(f"{QDRANT}/collections/docs", headers=h, timeout=20).status_code != 200:
        requests.put(f"{QDRANT}/collections/docs", headers=h, timeout=20,
                     json={"vectors": {"size": 384, "distance": "Cosine"}}).raise_for_status()
    points = [{"id": int(hashlib.md5(d["doc_id"].encode()).hexdigest()[:15], 16), "vector": v,
               "payload": {"doc_id": d["doc_id"], "role": d["role"], "title": d["title"], "text": d["text"]}}
              for d, v in zip(items, vecs)]
    requests.put(f"{QDRANT}/collections/docs/points?wait=true", headers=h, json={"points": points},
                 timeout=60).raise_for_status()
    return {"docs": len(points)}


@app.post("/search/docs")
def search_docs(body: dict):
    role = body.get("role", "viewer")
    q = embed([body["query"]])[0]
    flt = {"must": [{"key": "role", "match": {"any": ["viewer", "analyst"] if role == "analyst" else ["viewer"]}}]}
    r = requests.post(f"{QDRANT}/collections/docs/points/search", headers={"api-key": QDRANT_KEY},
                      json={"vector": q, "limit": body.get("limit", 3), "with_payload": True, "filter": flt},
                      timeout=30)
    r.raise_for_status()
    return [{"score": p["score"], **p["payload"]} for p in r.json()["result"]]


def write_delta(path, tbl, mode="overwrite", storage_options=None):
    # Ghi Delta; bảng 0 dòng: tạo bảng đúng schema rồi xóa hết dữ liệu cũ (deltalake không ghi được 0 dòng)
    if tbl.num_rows == 0:
        if mode == "append":
            return
        DeltaTable.create(path, schema=tbl.schema, mode="ignore", storage_options=storage_options)
        DeltaTable(path, storage_options=storage_options).delete()
        return
    write_deltalake(path, tbl, mode=mode, storage_options=storage_options)
