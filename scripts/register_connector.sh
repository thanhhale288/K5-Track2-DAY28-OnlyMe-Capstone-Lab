#!/bin/bash
# Đăng ký Debezium connector. Thay ${CDC_PASSWORD} từ .env rồi gửi tới Kafka Connect (cổng 28107).
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . "${ENV_FILE:-.env}"; set +a
python3 - <<'PY' | curl -sS -X PUT -H 'Content-Type: application/json' --data-binary @- "http://127.0.0.1:28107/connectors/day28-pg/config"
import json, os
cfg = json.load(open("connect/day28-pg.json"))["config"]
cfg["database.password"] = os.environ["CDC_PASSWORD"]
print(json.dumps(cfg))
PY
echo
