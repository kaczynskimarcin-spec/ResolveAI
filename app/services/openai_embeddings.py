"""Real OpenAI embeddings. Call only after a durable, explicitly approved reservation."""
from dataclasses import dataclass
from hashlib import sha256
import json
from time import perf_counter

from openai import OpenAI, APIError

from app.services.openai_service import OpenAIServiceError, REQUEST_TIMEOUT
from app.services.semantic_search import cosine

MODEL = "text-embedding-3-small"
DIMENSIONS = 512
PRICE_PER_MILLION = .02  # https://developers.openai.com/api/docs/models/text-embedding-3-small
PRICING_DATE = "2026-12-20"


def vector_key(value):
    return sha256(json.dumps([MODEL, DIMENSIONS, value], ensure_ascii=False).encode()).hexdigest()


@dataclass(frozen=True)
class EmbeddingResult:
    vectors: list[list[float]]
    tokens: int
    elapsed_ms: float


def embed(texts, *, api_key):
    if (not texts or len(texts) > 2048 or any(not t.strip() or len(t.encode()) > 8192 for t in texts)
        or sum(len(t.encode()) for t in texts)>250000):
        raise ValueError("Embedding input exceeds conservative token bounds")
    started = perf_counter()
    try:
        with OpenAI(api_key=api_key, base_url="https://api.openai.com/v1", timeout=REQUEST_TIMEOUT, max_retries=0) as client:
            result = client.embeddings.create(model=MODEL, input=texts, dimensions=DIMENSIONS, encoding_format="float")
    except APIError:
        raise OpenAIServiceError("Embedding request failed; not retried.") from None
    if result.model != MODEL or type(result.usage.total_tokens) is not int or result.usage.total_tokens < 0:
        raise OpenAIServiceError("Invalid embedding usage or model")
    rows = sorted(result.data, key=lambda row: row.index)
    if [row.index for row in rows] != list(range(len(texts))):
        raise OpenAIServiceError("Invalid embedding indices")
    vectors = [row.embedding for row in rows]
    for vector in vectors:
        if len(vector) != DIMENSIONS or cosine(vector, vector) < .99:
            raise OpenAIServiceError("Invalid embedding vector")
    return EmbeddingResult(vectors, result.usage.total_tokens, round((perf_counter()-started)*1000, 2))


def rank(query_vector, sources, vectors):
    """Cosine top-3, stable tie break; caller supplies only authorized current chunks."""
    return [source for _, source in sorted(
        ((cosine(query_vector, vectors[vector_key(source['title']+'\n'+source['excerpt'])]), source) for source in sources),
        key=lambda pair: (-pair[0], pair[1]['chunk_id']))[:3]]


def cached_search(session, query, *, employee_only=False, document_ids=None):
    """Real semantic RAG using explicitly funded vectors; this function NEVER calls API."""
    from fastapi import HTTPException
    from sqlalchemy import select
    from app.desk_models import KnowledgeChunk, KnowledgeDocument, SemanticVector
    from app.services.desk_support import redact
    from app.services.semantic_search import require_demo
    require_demo(session)
    query = redact(query.strip())
    cached_query = session.get(SemanticVector, vector_key(query))
    if cached_query is None or cached_query.model != MODEL or cached_query.dimensions != DIMENSIONS:
        raise HTTPException(409, 'Brak embeddingu zapytania. Uruchom jawnie budżetowaną ewaluację lub użyj wyszukiwania tekstowego.')
    rows = session.scalars(select(KnowledgeChunk).join(KnowledgeDocument).where(KnowledgeDocument.active.is_(True),
        KnowledgeDocument.employee_visible.is_(True) if employee_only else True,
        KnowledgeDocument.id.in_(document_ids) if document_ids is not None else True).order_by(KnowledgeChunk.id).limit(2001)).all()
    if len(rows)>2000: raise HTTPException(413, 'Lokalny indeks semantyczny obsługuje maks. 2000 fragmentów.')
    sources=[dict(chunk_id=c.id,document_id=c.document_id,version=c.version,title=redact(c.title),excerpt=redact(c.content)) for c in rows]
    keys=[vector_key(s['title']+'\n'+s['excerpt']) for s in sources]
    vectors={v.key:v.vector for v in session.scalars(select(SemanticVector).where(SemanticVector.key.in_(keys),
        SemanticVector.model==MODEL,SemanticVector.dimensions==DIMENSIONS))}
    if any(key not in vectors for key in keys):
        raise HTTPException(409, 'Indeks jest niepełny lub wiedza została zmieniona. Nie użyto nieaktualnych wektorów.')
    return rank(cached_query.vector,sources,vectors)
