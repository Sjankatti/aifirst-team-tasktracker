"""AI settings: choose local and cloud models. Managers edit; everyone can see which modes exist."""
from __future__ import annotations

import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ConfigDict, Field
from sqlalchemy.orm import Session

from ..ai import config_store as cs
from ..ai.llm import LLMUnavailable
from ..db import get_db
from ..schemas import NoNulModel
from ..models import AISetting, User
from ..security import current_user, require_manager
from ..services.audit import audit

router = APIRouter(prefix="/api/ai", tags=["ai-settings"])


class AISettingsIn(NoNulModel):
    model_config = ConfigDict(extra="forbid")
    default_mode: Literal["auto", "builtin", "local", "cloud"] = "auto"
    local_enabled: bool = False
    local_kind: Literal["ollama", "openai_compatible"] = "ollama"
    local_base_url: str = Field(default="", max_length=300)
    local_model: str = Field(default="", max_length=120)
    local_api_key: str | None = Field(default=None, max_length=400)   # None = keep, "" = remove
    cloud_enabled: bool = False
    cloud_kind: Literal["anthropic", "openai", "openai_compatible"] = "anthropic"
    cloud_base_url: str = Field(default="", max_length=300)
    cloud_model: str = Field(default="", max_length=120)
    cloud_api_key: str | None = Field(default=None, max_length=400)
    embed_source: Literal["none", "local", "cloud"] = "none"
    embed_model: str = Field(default="", max_length=120)
    fallback_to_other: bool = True


class TestIn(NoNulModel):
    model_config = ConfigDict(extra="forbid")
    target: Literal["local", "cloud", "embeddings"]


def _out(db: Session, s: AISetting) -> dict:
    env = cs._env_endpoint()
    return {
        "default_mode": s.default_mode, "fallback_to_other": s.fallback_to_other,
        "local": {"enabled": s.local_enabled, "kind": s.local_kind, "base_url": s.local_base_url, "model": s.local_model,
                  "has_key": bool(s.local_api_key_enc), "key_hint": cs.key_hint(s.local_api_key_enc)},
        "cloud": {"enabled": s.cloud_enabled, "kind": s.cloud_kind, "base_url": s.cloud_base_url, "model": s.cloud_model,
                  "has_key": bool(s.cloud_api_key_enc), "key_hint": cs.key_hint(s.cloud_api_key_enc)},
        "embeddings": {"source": s.embed_source, "model": s.embed_model},
        "environment_default": {"mode": env.mode, "kind": env.kind, "model": env.model} if env else None,
        "available": cs.available_modes(db),
        "defaults": {"local_model": cs.DEFAULT_LOCAL_MODEL, "cloud_model": cs.DEFAULT_CLOUD_MODEL, "embed_model": cs.DEFAULT_EMBED_MODEL},
    }


@router.get("/modes")
def modes(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return cs.available_modes(db)


@router.get("/settings")
def get_settings(manager: User = Depends(require_manager), db: Session = Depends(get_db)):
    return _out(db, cs.load(db))


@router.put("/settings")
def put_settings(data: AISettingsIn, manager: User = Depends(require_manager), db: Session = Depends(get_db)):
    s = db.get(AISetting, 1)
    if s is None:
        s = cs.load(db)
        db.add(s)
    s.default_mode, s.fallback_to_other = data.default_mode, data.fallback_to_other
    s.local_enabled, s.local_kind, s.local_model = data.local_enabled, data.local_kind, data.local_model.strip()
    s.local_base_url = cs.validate_base_url(data.local_base_url, "Local server address")
    s.cloud_enabled, s.cloud_kind, s.cloud_model = data.cloud_enabled, data.cloud_kind, data.cloud_model.strip()
    s.cloud_base_url = cs.validate_base_url(data.cloud_base_url, "Cloud API address")
    if data.local_api_key is not None:
        s.local_api_key_enc = cs.encrypt(data.local_api_key.strip())
    if data.cloud_api_key is not None:
        s.cloud_api_key_enc = cs.encrypt(data.cloud_api_key.strip())
    s.embed_source, s.embed_model = data.embed_source, data.embed_model.strip()
    if s.local_enabled and not s.local_base_url:
        raise HTTPException(422, "Enter the local model server address, for example http://lab-server:11434")
    if s.cloud_enabled and s.cloud_kind == "openai_compatible" and not s.cloud_base_url:
        raise HTTPException(422, "Enter the API address for the OpenAI-compatible cloud service")
    if s.cloud_enabled and s.cloud_kind != "openai_compatible" and not s.cloud_api_key_enc:
        raise HTTPException(422, "Enter the cloud provider's API key")
    s.updated_by_id = manager.id
    audit(db, manager.id, "ai.settings_update", None, None, {
        "default_mode": s.default_mode, "local": [s.local_enabled, s.local_kind, s.local_model],
        "cloud": [s.cloud_enabled, s.cloud_kind, s.cloud_model], "embed": [s.embed_source, s.embed_model],
        "keys_changed": [k for k, v in (("local", data.local_api_key), ("cloud", data.cloud_api_key)) if v is not None]},
        ai_related=True)
    db.commit()
    return _out(db, s)


@router.post("/settings/test")
def test_connection(data: TestIn, manager: User = Depends(require_manager), db: Session = Depends(get_db)):
    """Send one tiny request to the saved endpoint and report what happened."""
    started = time.monotonic()
    try:
        if data.target == "embeddings":
            res = cs.embed(db, ["connection test"])
            if res is None:
                return {"ok": False, "message": "Embeddings are off, or the chosen endpoint is not set up (Anthropic has no embeddings API)."}
            vectors, model = res
            return {"ok": True, "message": f"Embeddings work: {model} returned {len(vectors[0])} dimensions.",
                    "ms": int((time.monotonic() - started) * 1000)}
        ep = cs.endpoints(db).get(data.target)
        if ep is None:
            return {"ok": False, "message": f"No {data.target} model is set up and saved yet."}
        reply = cs.build(ep).chat("Reply with the single word OK.", [{"role": "user", "content": "Connection test"}], []).text
        return {"ok": True, "message": f"{ep.model} answered: {reply.strip()[:80] or '(empty reply)'}",
                "ms": int((time.monotonic() - started) * 1000)}
    except LLMUnavailable as exc:
        return {"ok": False, "message": f"{exc}. Check the address, model name and key, and that this server can reach it.",
                "ms": int((time.monotonic() - started) * 1000)}
