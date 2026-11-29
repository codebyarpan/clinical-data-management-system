"""Note chunking, embedding and patient-scoped vector search (Sections 3.2.5 and 4.2.8)."""
from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..config import settings
from .dbutil import pid_param
from .llm import LLMError, OllamaClient

log = logging.getLogger(__name__)


def chunk_words(body: str, size: int | None = None, overlap: int | None = None) -> list[str]:
    """Split text into chunks of ~`size` words overlapping by `overlap` words."""
    size = size or settings.chunk_words
    overlap = settings.chunk_overlap if overlap is None else overlap
    if overlap >= size:
        raise ValueError("overlap must be smaller than chunk size")
    words = (body or "").split()
    if not words:
        return []
    if len(words) <= size:
        return [" ".join(words)]
    chunks, start, step = [], 0, size - overlap
    while start < len(words):
        chunks.append(" ".join(words[start:start + size]))
        if start + size >= len(words):
            break
        start += step
    return chunks


@dataclass
class RetrievedChunk:
    chunk_id: int
    note_id: int
    note_type: str | None
    note_date: str | None
    content: str
    similarity: float

    def as_source(self) -> dict:
        return {"type": "note_chunk", "chunk_id": self.chunk_id, "note_id": self.note_id,
                "note_type": self.note_type, "note_date": self.note_date,
                "excerpt": self.content[:400], "similarity": round(self.similarity, 3)}


def _vec(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


def index_notes(db: Session, llm: OllamaClient, patient_ids: Iterable[str] | None = None,
                batch: int = 32) -> int:
    """Chunk every note that has no chunks yet, embed the chunks and store them."""
    notes = db.execute(text("""
        SELECT n.id, n.patient_id::text, n.body FROM clinical_notes n
        WHERE NOT EXISTS (SELECT 1 FROM note_chunks c WHERE c.note_id = n.id)
          AND (CAST(:pids AS uuid[]) IS NULL OR n.patient_id = ANY(CAST(:pids AS uuid[])))
        ORDER BY n.id"""), {"pids": pid_param(patient_ids)}).fetchall()
    pending = [(nid, pid, pos, c) for nid, pid, body in notes for pos, c in enumerate(chunk_words(body))]
    done = 0
    for i in range(0, len(pending), batch):
        part = pending[i:i + batch]
        try:
            vecs = llm.embed([c for *_, c in part], kind="document")
        except LLMError as e:
            log.warning("Embedding failed, notes left unindexed for now: %s", e)
            break
        db.execute(text("""INSERT INTO note_chunks (note_id, patient_id, position, content, embedding)
                           VALUES (:n, CAST(:p AS uuid), :pos, :c, CAST(:e AS vector))"""),
                   [{"n": nid, "p": pid, "pos": pos, "c": c, "e": _vec(v)}
                    for (nid, pid, pos, c), v in zip(part, vecs)])
        done += len(part)
    return done


def search(db: Session, llm: OllamaClient, patient_id: str, query: str, k: int | None = None) -> list[RetrievedChunk]:
    """Patient filter is applied BEFORE similarity ranking, so other patients' notes are never returned."""
    qv = llm.embed([query], kind="query")[0]
    rows = db.execute(text("""
        SELECT c.id, c.note_id, n.note_type, n.note_date::text, c.content,
               1 - (c.embedding <=> CAST(:q AS vector)) AS sim
        FROM note_chunks c JOIN clinical_notes n ON n.id = c.note_id
        WHERE c.patient_id = CAST(:pid AS uuid) AND c.embedding IS NOT NULL
        ORDER BY c.embedding <=> CAST(:q AS vector)
        LIMIT :k"""), {"q": _vec(qv), "pid": patient_id, "k": k or settings.retrieval_k}).fetchall()
    return [RetrievedChunk(*r) for r in rows]
