FROM python:3.11-slim
RUN useradd -u 65534 -M -s /usr/sbin/nologin sandboxuser 2>/dev/null || true
WORKDIR /srv
RUN pip install --no-cache-dir fastapi==0.115.0 uvicorn==0.30.6 pydantic==2.9.2
COPY sandbox/app.py .
USER 65534
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
