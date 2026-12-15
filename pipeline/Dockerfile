FROM python:3.11-slim
WORKDIR /srv
COPY pipeline/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY pipeline/app.py .
COPY contracts /srv/contracts
COPY data/docs /srv/data/docs
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
