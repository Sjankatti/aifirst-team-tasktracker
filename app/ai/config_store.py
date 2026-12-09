"""Local and cloud model configuration.

Managers choose the models in the app (AI settings page). Two kinds of endpoint can be configured:

* **Local**  - a model server the organisation runs itself, e.g. Ollama on a lab machine or a DGX
  (``http://<host>:11434``), or any OpenAI-compatible server (vLLM, LM Studio, llama.cpp).
  Data stays on that machine. The app server must be able to reach it over the network.
* **Cloud**  - a hosted provider: Anthropic, OpenAI, or any OpenAI-compatible service (OpenRouter, Groq...).

Each person picks Built-in / Local / Cloud in the assistant; "auto" prefers Local, then Cloud.
Settings in the database win over the environment variables (LLM_PROVIDER etc.), which still work as a
default so existing deployments keep behaving the same way.

API keys are encrypted with a key derived from SECRET_KEY and are never sent back to the browser.
"""
from __future__ import annotations

import base64
import hashlib
import logging
from dataclasses import dataclass
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..config import settings
from ..models import AISetting
from . import llm

log = logging.getLogger("tasktracker.ai.config")

MODES = ("auto", "builtin", "local", "cloud")
LOCAL_KINDS = ("ollama", "openai_compatible")
CLOUD_KINDS = ("anthropic", "openai", "openai_compatible")
DEFAULT_LOCAL_MODEL = "llama3.1"
DEFAULT_CLOUD_MODEL = {"anthropic": "claude-haiku-5-5", "openai": "gpt-4o-mini", "openai_compatible": ""}
DEFAULT_EMBED_MODEL = {"local": "nomic-embed-text", "cloud": "text-embedding-3-small"}


# ---------------------------------------------------------------- secrets

def _fernet() -> Fernet:
    key = hashlib.sha256(("tasktracker-ai-settings:" + settings.secret_key).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt(secret: str) -> str:
    return _fernet().encrypt(secret.encode()).decode() if secret else ""


def decrypt(token: str) -> str:
    if not token:
        return ""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        log.warning("Stored API key cannot be decrypted (SECRET_KEY changed?). Re-enter it in AI settings.")
        return ""


def key_hint(token: str) -> str | None:
    plain = decrypt(token)
    return f"…{plain[-4:]}" if plain else None


# ---------------------------------------------------------------- validation

_BLOCKED_HOSTS = {"169.254.169.254", "metadata.google.internal", "metadata", "100.100.100.200", "fd00:ec2::254", "0.0.0.0"}


def validate_base_url(url: str, field: str) -> str:
    """Endpoints are set by managers; still refuse non-HTTP schemes and cloud metadata services."""
    url = (url or "").strip().rstrip("/")
    if not url:
        return ""
    p = urlparse(url)
    if p.scheme not in {"http", "https"} or not p.hostname:
        raise HTTPException(422, f"{field}: use a full http:// or https:// address")
    host = p.hostname.lower()
    if host in _BLOCKED_HOSTS or host.startswith("169.254."):
        raise HTTPException(422, f"{field}: that address is not allowed")
    if p.username or p.password:
        raise HTTPException(422, f"{field}: put credentials in the API key field, not in the address")
    return url


# ---------------------------------------------------------------- settings row

def load(db: Session) -> AISetting:
    """The saved settings, or an unsaved default row (nothing is written on read)."""
    row = db.get(AISetting, 1)
    return row if row is not None else AISetting(id=1, default_mode="auto", local_enabled=False, local_kind="ollama",
                                                 local_base_url="", local_model="", local_api_key_enc="",
                                                 cloud_enabled=False, cloud_kind="anthropic", cloud_base_url="",
                                                 cloud_model="", cloud_api_key_enc="", embed_source="none",
                                                 embed_model="", fallback_to_other=True)


@dataclass
class Endpoint:
    mode: str          # local | cloud
    kind: str          # ollama | openai_compatible | anthropic | openai
    base_url: str
    model: str
    api_key: str
    source: str        # settings | environment

    @property
    def label(self) -> str:
        return f"{self.mode}:{self.model or self.kind}"


def _env_endpoint() -> Endpoint | None:
    if not settings.llm_enabled:
        return None
    p = settings.llm_provider
    model = settings.llm_model or llm.DEFAULT_MODELS.get(p, "")
    if p == "ollama":
        return Endpoint("local", "ollama", settings.llm_base_url or "http://localhost:11434", model, settings.llm_api_key, "environment")
    if p in {"openai", "anthropic"}:
        return Endpoint("cloud", p, settings.llm_base_url, model, settings.llm_api_key, "environment")
    return None


def endpoints(db: Session) -> dict[str, Endpoint]:
    """Configured endpoints by mode ('local', 'cloud')."""
    s = load(db)
    out: dict[str, Endpoint] = {}
    if s.local_enabled and s.local_base_url:
        out["local"] = Endpoint("local", s.local_kind, s.local_base_url, s.local_model or DEFAULT_LOCAL_MODEL,
                                decrypt(s.local_api_key_enc), "settings")
    if s.cloud_enabled:
        key = decrypt(s.cloud_api_key_enc)
        if key or s.cloud_kind == "openai_compatible":
            out["cloud"] = Endpoint("cloud", s.cloud_kind, s.cloud_base_url, s.cloud_model or DEFAULT_CLOUD_MODEL[s.cloud_kind],
                                    key, "settings")
    env = _env_endpoint()
    if env and env.mode not in out:
        out[env.mode] = env
    return out


def available_modes(db: Session) -> dict:
    eps = endpoints(db)
    s = load(db)
    return {"builtin": True, "local": "local" in eps, "cloud": "cloud" in eps, "default": s.default_mode,
            "models": {m: e.model for m, e in eps.items()}}


def _openai_base(ep: Endpoint) -> str:
    base = (ep.base_url or ("https://api.openai.com/v1" if ep.kind == "openai" else "")).rstrip("/")
    if ep.kind == "ollama" and not base.endswith("/v1"):
        base += "/v1"
    return base


def build(ep: Endpoint) -> llm.Provider:
    if ep.kind == "anthropic":
        prov: llm.Provider = llm.Anthropic(ep.base_url, ep.api_key, ep.model)
    else:
        prov = llm.OpenAICompatible(_openai_base(ep), ep.api_key, ep.model)
    prov.name = ep.label
    return prov


def providers_for(db: Session, mode: str | None) -> list[llm.Provider]:
    """Models to try, in order, for a requested mode. An empty list means use the built-in assistant."""
    override = llm.get_override()
    if override is not None:
        return [override]
    s = load(db)
    mode = mode if mode in MODES else "auto"
    if mode == "auto":
        mode = s.default_mode if s.default_mode in MODES else "auto"
    if mode == "builtin":
        return []
    eps = endpoints(db)
    order = {"local": ["local", "cloud"], "cloud": ["cloud", "local"], "auto": ["local", "cloud"]}[mode]
    if mode != "auto" and not s.fallback_to_other:
        order = order[:1]
    return [build(eps[m]) for m in order if m in eps]


def embedding_endpoint(db: Session) -> Endpoint | None:
    s = load(db)
    if s.embed_source not in {"local", "cloud"}:
        return None
    ep = endpoints(db).get(s.embed_source)
    if ep is None or ep.kind == "anthropic":   # Anthropic has no embeddings API
        return None
    model = s.embed_model or DEFAULT_EMBED_MODEL[s.embed_source]
    return Endpoint(ep.mode, ep.kind, ep.base_url, model, ep.api_key, ep.source)


def embed(db: Session, texts: list[str]) -> tuple[list[list[float]], str] | None:
    """Embed texts with the configured embedding model. None when embeddings are off; raises LLMUnavailable on failure."""
    ep = embedding_endpoint(db)
    if ep is None:
        return None
    if llm.get_override() is not None and hasattr(llm.get_override(), "embed"):   # tests
        return llm.get_override().embed(texts), ep.model
    return llm.embed_texts(_openai_base(ep), ep.api_key, ep.model, texts), ep.model


def complete(db: Session, mode: str | None, system: str, prompt: str) -> tuple[str | None, str]:
    """One-shot completion (no tools) with fallback. Returns (text, provider label) or (None, 'builtin')."""
    for prov in providers_for(db, mode):
        try:
            text = prov.chat(system, [{"role": "user", "content": prompt}], []).text.strip()
            if text:
                return text, prov.name
        except llm.LLMUnavailable as exc:
            log.warning("Model %s unavailable: %s", prov.name, exc)
    return None, "builtin"
