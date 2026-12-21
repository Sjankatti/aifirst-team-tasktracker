"""Knowledge base (RAG) API: upload documents, ask questions with cited answers."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..ai import config_store
from ..db import get_db
from ..schemas import NoNulModel
from ..models import KBChunk, KBDocument, User
from ..security import current_user, require_manager
from ..services import knowledge as K
from ..services.audit import audit
from ..services.completion import safe_filename

router = APIRouter(prefix="/api/kb", tags=["knowledge"])


class TextDocIn(NoNulModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=2, max_length=200)
    text: str = Field(min_length=20, max_length=200_000)
    visibility: Literal["team", "private"] = "team"


class AskIn(NoNulModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=2, max_length=1000)
    mode: Literal["auto", "builtin", "local", "cloud"] = "auto"
    include_tasks: bool = True


def _doc_out(db: Session, viewer: User, d: KBDocument) -> dict:
    return {"id": d.id, "title": d.title, "filename": d.filename, "content_type": d.content_type, "size_bytes": d.size_bytes,
            "owner": d.owner.full_name if d.owner else None, "visibility": d.visibility, "chunk_count": d.chunk_count,
            "embedded": d.embedded, "embed_model": d.embed_model or None, "created_at": d.created_at.isoformat() + "Z",
            "can_delete": K.can_delete(db, viewer, d)}


@router.get("/documents")
def list_documents(user: User = Depends(current_user), db: Session = Depends(get_db)):
    docs = db.scalars(K.visible_documents_query(db, user).order_by(KBDocument.created_at.desc())).all()
    ep = config_store.embedding_endpoint(db)
    return {"documents": [_doc_out(db, user, d) for d in docs],
            "embeddings": {"on": ep is not None, "model": ep.model if ep else None,
                           "missing": sum(1 for d in docs if ep and not (d.embedded and d.embed_model == ep.model))},
            "limits": {"max_bytes": K.MAX_DOC_BYTES, "types": sorted(K.DOC_TYPES)}}


@router.post("/documents", status_code=201)
async def upload_document(request: Request, filename: str = Query(min_length=1, max_length=200),
                          title: str = Query(default="", max_length=200),
                          visibility: Literal["team", "private"] = Query(default="team"),
                          user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Upload a document. The request body is the raw file (no multipart encoding)."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > K.MAX_DOC_BYTES:
        raise HTTPException(413, f"The file is too large (limit {K.MAX_DOC_BYTES / 1_000_000:.1f} MB)")
    name = safe_filename(filename)
    data = await request.body()
    doc, warning = K.ingest(db, user, title or name.rsplit(".", 1)[0], name, data=data, visibility=visibility)
    return {"document": _doc_out(db, user, doc), "warning": warning}


@router.post("/documents/text", status_code=201)
def add_text(data: TextDocIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    doc, warning = K.ingest(db, user, data.title, safe_filename(data.title) + ".txt", text=data.text, visibility=data.visibility)
    return {"document": _doc_out(db, user, doc), "warning": warning}


def _visible_doc(db: Session, user: User, doc_id: int) -> KBDocument:
    doc = db.scalar(K.visible_documents_query(db, user).where(KBDocument.id == doc_id))
    if doc is None:
        raise HTTPException(404, "Document not found")
    return doc


@router.get("/documents/{doc_id}")
def get_document(doc_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    doc = _visible_doc(db, user, doc_id)
    chunks = db.scalars(select(KBChunk).where(KBChunk.document_id == doc.id).order_by(KBChunk.ord).limit(3)).all()
    return {**_doc_out(db, user, doc), "preview": [c.text for c in chunks]}


@router.delete("/documents/{doc_id}")
def delete_document(doc_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    doc = _visible_doc(db, user, doc_id)
    if not K.can_delete(db, user, doc):
        raise HTTPException(403, "Only the person who added it, or their manager, can delete this document")
    audit(db, user.id, "kb.document_delete", "kb_document", doc.id, {"title": doc.title})
    db.delete(doc)
    db.commit()
    return {"ok": True}


@router.post("/ask")
def ask(data: AskIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return K.answer(db, user, data.question, data.mode, data.include_tasks)


@router.post("/reindex")
def reindex(manager: User = Depends(require_manager), db: Session = Depends(get_db)):
    return K.reindex(db, manager)
