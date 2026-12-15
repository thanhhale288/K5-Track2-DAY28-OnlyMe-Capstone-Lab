"""Sandbox chạy Python lạ: không mạng (container nằm trên mạng nội bộ), FS chỉ đọc, user 65534, giới hạn thời gian và bộ nhớ."""
import os, resource, subprocess, tempfile, time
from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="day28-sandbox")
MAX_CODE = 4000


class Run(BaseModel):
    code: str
    timeout: int = 10


def _limits():
    resource.setrlimit(resource.RLIMIT_AS, (256 * 1024 * 1024, 256 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
    resource.setrlimit(resource.RLIMIT_NPROC, (32, 32))


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/run")
def run(req: Run):
    if len(req.code) > MAX_CODE:
        return {"ok": False, "error": "code quá dài", "stdout": "", "runtime": 0}
    timeout = min(max(req.timeout, 1), 10)
    t0 = time.time()
    with tempfile.NamedTemporaryFile("w", suffix=".py", dir="/tmp", delete=False) as f:
        f.write(req.code)
        path = f.name
    try:
        p = subprocess.run(["python3", "-I", path], capture_output=True, text=True, timeout=timeout,
                           preexec_fn=_limits, cwd="/tmp", env={"PATH": "/usr/local/bin:/usr/bin:/bin"})
        out = {"ok": p.returncode == 0, "stdout": p.stdout[-2000:], "stderr": p.stderr[-1000:],
               "exit_code": p.returncode}
    except subprocess.TimeoutExpired:
        out = {"ok": False, "stdout": "", "stderr": "hết thời gian", "exit_code": -1}
    finally:
        os.unlink(path)
    out["runtime"] = round(time.time() - t0, 3)
    return out
