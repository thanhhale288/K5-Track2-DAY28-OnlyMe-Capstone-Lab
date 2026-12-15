#!/usr/bin/env python3
"""Tạo JWT HS256 cho thử nghiệm: python3 scripts/mint_token.py <sub> <role>. Đọc JWT_SECRET từ .env, in token ra stdout."""
import base64, hashlib, hmac, json, sys, time
from pathlib import Path

def b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()

def mint(sub, role, secret, ttl=3600):
    head = b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = b64(json.dumps({"sub": sub, "role": role, "exp": int(time.time()) + ttl}).encode())
    sig = b64(hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
    return f"{head}.{body}.{sig}"

if __name__ == "__main__":
    env = {}
    for line in (Path(__file__).resolve().parent.parent / ".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            env[k] = v.strip()
    print(mint(sys.argv[1], sys.argv[2], env["JWT_SECRET"]))
