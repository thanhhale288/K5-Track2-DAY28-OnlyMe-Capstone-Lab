#!/usr/bin/env python3
"""Tạo .env và .llm.env cho máy trống. Không ghi đè file đã có; không in giá trị bí mật.
Dùng: python3 scripts/make_env.py [thư_mục_gốc]"""
import os, secrets, sys

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULTS = {"LLM_MODEL": "deepseek/deepseek-chat"}
SKIP = {"LLM_API_KEY"}  # khóa mô hình nằm trong .llm.env, không nằm trong .env
EXTRA_HEX = {
    "CLICKHOUSE_PASSWORD": 16, "REDIS_PASSWORD": 16, "LANGFUSE_SALT": 16,
    "LANGFUSE_NEXTAUTH_SECRET": 16, "LANGFUSE_INIT_USER_PASSWORD": 12, "GRAFANA_ADMIN_PASSWORD": 12,
    "LANGFUSE_ENCRYPTION_KEY": 32,
}


def hexs(n):
    return secrets.token_hex(n)


def main():
    env_path = os.path.join(ROOT, ".env")
    llm_path = os.path.join(ROOT, ".llm.env")
    lf_pub, lf_sec = "pk-lf-" + hexs(16), "sk-lf-" + hexs(16)
    if os.path.exists(env_path):
        print(".env đã có: giữ nguyên")
    else:
        out = []
        for raw in open(os.path.join(ROOT, ".env.example"), encoding="utf-8"):
            line = raw.rstrip("\n")
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                k = k.strip()
                if k in SKIP:
                    continue
                if not v.strip():
                    v = DEFAULTS.get(k) or hexs(16)
                line = f"{k}={v}"
            out.append(line)
        out.append("")
        for k, n in EXTRA_HEX.items():
            out.append(f"{k}={hexs(n)}")
        out.append(f"LANGFUSE_PUBLIC_KEY={lf_pub}")
        out.append(f"LANGFUSE_SECRET_KEY={lf_sec}")
        with open(env_path, "w", encoding="utf-8") as f:
            f.write("\n".join(out) + "\n")
        os.chmod(env_path, 0o600)
        print(".env đã tạo (bí mật sinh ngẫu nhiên)")
    if os.path.exists(llm_path):
        print(".llm.env đã có: giữ nguyên")
    else:
        lines = [
            "# Khóa mô hình. Không commit file này. Điền DEEPSEEK_API_KEY (hoặc nhà cung cấp khác, đổi model trong .env).",
            "DEEPSEEK_API_KEY=",
            f"LANGFUSE_PUBLIC_KEY={lf_pub}",
            f"LANGFUSE_SECRET_KEY={lf_sec}",
            "LANGFUSE_HOST=http://langfuse-web:3000",
            "",
        ]
        with open(llm_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        os.chmod(llm_path, 0o600)
        print(".llm.env đã tạo: cần điền DEEPSEEK_API_KEY")


if __name__ == "__main__":
    main()
