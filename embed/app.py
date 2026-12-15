"""Dịch vụ embedding thay cho vLLM (không chạy được trên macOS ARM). API tương thích OpenAI: POST /v1/embeddings."""
import os
from typing import List, Union
from fastapi import FastAPI
from pydantic import BaseModel
from sentence_transformers import SentenceTransformer

MODEL_ID = os.environ.get("EMBED_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
model = SentenceTransformer(MODEL_ID)
app = FastAPI()


class EmbReq(BaseModel):
    model: str = ""
    input: Union[str, List[str]]


@app.get("/health")
def health():
    return {"ok": True, "model": MODEL_ID, "dim": model.get_sentence_embedding_dimension()}


@app.post("/v1/embeddings")
def embeddings(req: EmbReq):
    texts = [req.input] if isinstance(req.input, str) else list(req.input)
    vecs = model.encode(texts, normalize_embeddings=True).tolist()
    data = [{"object": "embedding", "index": i, "embedding": v} for i, v in enumerate(vecs)]
    tokens = sum(len(t.split()) for t in texts)
    return {"object": "list", "data": data, "model": MODEL_ID, "usage": {"prompt_tokens": tokens, "total_tokens": tokens}}
