#!/usr/bin/env python3
"""Khởi tạo sau make up: nạp schema, nạp seed khi bảng CRM trống, đăng ký connector CDC,
chạy pipeline (bronze -> silver -> contract -> gold -> publish) đến khi có Gold, rồi nạp tài liệu vào Qdrant.
Chạy lại nhiều lần vẫn an toàn: schema là IF NOT EXISTS, seed chỉ nạp khi bảng trống."""
import json, os, subprocess, sys, time, urllib.error, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROFILES = ["--profile", "core", "--profile", "agents", "--profile", "data", "--profile", "observability"]
PIPE = "http://127.0.0.1:28109"
CONNECT = "http://127.0.0.1:28107"


def compose(*args, input_text=None):
    return subprocess.run(["docker", "compose", "--env-file", ".env", *PROFILES, *args],
                          cwd=ROOT, input=input_text, capture_output=True, text=True)


def psql(sql):
    r = compose("exec", "-T", "postgres", "psql", "-v", "ON_ERROR_STOP=1", "-U", "postgres", "-d", "day28", "-tA", "-c", sql)
    return r.returncode, r.stdout.strip()


def http(method, url, body=None, timeout=120):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:
        return 0, str(e)


def wait_for(fn, label, tries=60, delay=5):
    for _ in range(tries):
        if fn():
            return
        time.sleep(delay)
    sys.exit(f"{label}: chưa sẵn sàng sau {tries * delay}s")


def main():
    print("1/5 chờ Postgres")
    wait_for(lambda: psql("select 1")[0] == 0, "Postgres")

    print("2/5 nạp schema (idempotent) và seed khi bảng CRM trống")
    schema = open(os.path.join(ROOT, "db", "schema.sql"), encoding="utf-8").read()
    r = compose("exec", "-T", "postgres", "psql", "-v", "ON_ERROR_STOP=1", "-U", "postgres", "-d", "day28", input_text=schema)
    if r.returncode != 0:
        sys.exit("schema lỗi: " + r.stderr[-300:])
    code, count = psql("select count(*) from crm.accounts")
    if code != 0:
        sys.exit("không đếm được crm.accounts")
    if count == "0":
        seed = open(os.path.join(ROOT, "db", "seed", "seed.sql"), encoding="utf-8").read()
        r = compose("exec", "-T", "postgres", "psql", "-v", "ON_ERROR_STOP=1", "-U", "postgres", "-d", "day28", input_text=seed)
        if r.returncode != 0:
            sys.exit("seed lỗi: " + r.stderr[-300:])
        print("   đã nạp seed")
    else:
        print(f"   bảng CRM đã có {count} dòng, bỏ qua seed")

    print("3/5 đăng ký connector Debezium")
    wait_for(lambda: http("GET", CONNECT + "/connectors", timeout=5)[0] == 200, "Kafka Connect")
    if http("GET", CONNECT + "/connectors/day28-pg", timeout=5)[0] != 200:
        r = subprocess.run(["bash", "scripts/register_connector.sh"], cwd=ROOT, capture_output=True, text=True)
        if r.returncode != 0:
            sys.exit("đăng ký connector lỗi: " + r.stderr[-300:])
    print("   connector day28-pg có mặt")

    print("4/5 chạy pipeline đến khi có Gold")
    wait_for(lambda: http("GET", PIPE + "/health", timeout=5)[0] == 200, "pipeline")
    ready = False
    for _ in range(40):
        for step in ["bronze", "silver", "contract", "gold", "publish"]:
            http("POST", f"{PIPE}/steps/{step}", {}, timeout=300)
        st, _ = http("GET", PIPE + "/facts/C-0001", timeout=20)
        if st == 200:
            ready = True
            break
        time.sleep(10)
    if not ready:
        sys.exit("pipeline chưa có Gold sau khi chạy")
    print("   Gold đã có dữ liệu")

    print("5/5 nạp tài liệu vào Qdrant")
    for _ in range(20):
        st, body = http("POST", PIPE + "/steps/docs", {}, timeout=300)
        if st == 200:
            print("   tài liệu đã index:", body[:120])
            return
        time.sleep(10)
    sys.exit("nạp tài liệu lỗi (cần LiteLLM embed sẵn sàng)")


if __name__ == "__main__":
    main()
