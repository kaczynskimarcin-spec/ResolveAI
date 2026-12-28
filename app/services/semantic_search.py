"""Free simulator and vector math. Real SDK provider lives in openai_embeddings.py."""
from hashlib import sha256
import math
import re
from typing import Protocol
import unicodedata

from fastapi import HTTPException
from sqlalchemy import select, text

from app.desk_models import KnowledgeChunk, KnowledgeDocument, KnowledgeEmbedding


def require_demo(session):
    database = session.get_bind().url.database or ""
    if not re.fullmatch(r"resolveai_demo(?:_[a-z0-9_]{1,40})?", database):
        raise HTTPException(403, "Ewaluacja wymaga osobnej bazy z zestawem testowym.")
    marker = session.scalar(text("SELECT shobj_description(oid, 'pg_database') FROM pg_database WHERE datname=current_database()"))
    if marker != "ResolveAI synthetic demo database; managed by scripts.seed_demo v1":
        raise HTTPException(403, "Baza nie ma znacznika zestawu testowego.")


class EmbeddingProvider(Protocol):
    model: str
    dimensions: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class DemoEmbeddingProvider:
    """Hashed term vectors with a tiny explicit synonym map; NOT a semantic ML model."""
    model = "demo-hash-concepts-v1"
    dimensions = 128

    def embed(self, texts):
        aliases = {word: concept for concept, words in {
            "remote": "vpn zdalny zdalne remote polaczenie lacznosc",
            "password": "haslo hasla password login logowanie",
            "screen": "monitor ekran display screen dock",
            "printer": "drukarka drukowanie wydruk printer print",
            "mail": "outlook poczta email mail",
        }.items() for word in words.split()}
        output = []
        for value in texts:
            value = "".join(c for c in unicodedata.normalize("NFKD", value.lower().replace("ł", "l")) if not unicodedata.combining(c))
            vector = [0.] * self.dimensions
            for word in re.findall(r"\w{3,}", value):
                if word in {"nie", "jest", "sie", "oraz", "dla", "the", "and", "with"}: continue
                term = aliases.get(word, word)
                index = int.from_bytes(sha256(term.encode()).digest()[:2], "big") % self.dimensions
                vector[index] += 1
            norm = math.sqrt(sum(x*x for x in vector))
            output.append([x/norm for x in vector] if norm else vector)
        return output


PROVIDER = DemoEmbeddingProvider()


def cosine(first, second):
    if not first or len(first) != len(second) or len(first) > 4096:
        raise ValueError("Incompatible embedding dimensions")
    if any(type(x) not in {float, int} or not math.isfinite(x) for x in [*first, *second]):
        raise ValueError("Invalid embedding values")
    first_norm, second_norm = math.hypot(*first), math.hypot(*second)
    return sum((x/first_norm)*(y/second_norm) for x,y in zip(first,second)) if first_norm and second_norm else 0.


def chunk_hash(chunk):
    return sha256((chunk.title + "\n" + chunk.content).encode()).hexdigest()


def index_demo(session):
    require_demo(session)
    # Serialize indexers and cap CPU/memory in this portfolio implementation.
    session.execute(text("SELECT pg_advisory_xact_lock(hashtext('resolveai-demo-embedding-index'))"))
    chunks = session.scalars(select(KnowledgeChunk).join(KnowledgeDocument).where(KnowledgeDocument.active.is_(True)).order_by(KnowledgeChunk.id).limit(2001)).all()
    if len(chunks) > 2000: raise HTTPException(413, "Lokalny indeks obsługuje maks. 2000 fragmentów.")
    changed = 0
    for chunk in chunks:
        cached = session.get(KnowledgeEmbedding, chunk.id)
        fingerprint = chunk_hash(chunk)
        if cached and (cached.model, cached.content_hash, cached.dimensions) == (PROVIDER.model, fingerprint, PROVIDER.dimensions): continue
        values = dict(model=PROVIDER.model, dimensions=PROVIDER.dimensions, content_hash=fingerprint, vector=PROVIDER.embed([chunk.title + " " + chunk.content])[0])
        if cached:
            for key, value in values.items(): setattr(cached,key,value)
        else: session.add(KnowledgeEmbedding(chunk_id=chunk.id, **values))
        changed += 1
    session.commit()
    return dict(model=PROVIDER.model, indexed=len(chunks), changed=changed, mock=True, cost_usd=0)


def hybrid_rows(session, query, lexical, *, employee_only=False, document_ids=None):
    # Paid/live databases always retain lexical search, even if a stale setting requests demo mode.
    if not (session.get_bind().url.database or "").startswith("resolveai_demo"): return lexical
    audience = KnowledgeDocument.employee_visible.is_(True) if employee_only else True
    corpus = KnowledgeDocument.id.in_(document_ids) if document_ids is not None else True
    pairs = session.execute(select(KnowledgeChunk, KnowledgeEmbedding).join(KnowledgeDocument).join(KnowledgeEmbedding)
        .where(KnowledgeDocument.active.is_(True), audience, corpus, KnowledgeEmbedding.model == PROVIDER.model)
        .order_by(KnowledgeChunk.id).limit(2000)).all()
    vector = PROVIDER.embed([query])[0]
    ranked = []
    for chunk, embedded in pairs:
        if embedded.content_hash != chunk_hash(chunk) or embedded.dimensions != PROVIDER.dimensions: continue
        try: similarity = cosine(vector, embedded.vector)
        except ValueError: continue
        if similarity >= .15: ranked.append((similarity, chunk))
    semantic = [chunk for _,chunk in sorted(ranked,key=lambda pair:(-pair[0],pair[1].id))[:10]]
    scores, lookup = {}, {}
    for sequence in (lexical, semantic):
        for rank,chunk in enumerate(sequence,1):
            scores[chunk.id] = scores.get(chunk.id,0) + 1/(60+rank)
            lookup[chunk.id] = chunk
    return [lookup[key] for key in sorted(scores,key=lambda key:(-scores[key],key))[:3]]
