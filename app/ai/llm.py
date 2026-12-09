"""Provider-agnostic LLM client with tool calling.

Configure with LLM_PROVIDER = none | openai | anthropic | ollama  (see .env.example).
`openai` speaks the OpenAI Chat Completions API, so it also works with any compatible
endpoint (Azure OpenAI proxies, OpenRouter, Groq, vLLM, LM Studio…) via LLM_BASE_URL.
API keys never leave the server.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

import httpx

from ..config import settings

log = logging.getLogger("tasktracker.llm")


class LLMUnavailable(Exception):
    pass


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class LLMResponse:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)


# Neutral message format used by the agent:
#   {"role": "user"|"assistant", "content": str, "tool_calls": [ToolCall]?}
#   {"role": "tool", "tool_call_id": str, "name": str, "content": str}


class Provider:
    name = "base"

    def chat(self, system: str, messages: list[dict], tools: list[dict]) -> LLMResponse:  # pragma: no cover
        raise NotImplementedError


DEFAULT_MODELS = {"openai": "gpt-4o-mini", "anthropic": "claude-haiku-5-5", "ollama": "llama3.1"}


class OpenAICompatible(Provider):
    name = "openai"

    def __init__(self, base_url: str, api_key: str, model: str):
        self.base_url, self.api_key, self.model = base_url.rstrip("/"), api_key, model

    def chat(self, system, messages, tools):
        out: list[dict[str, Any]] = [{"role": "system", "content": system}]
        for m in messages:
            if m["role"] == "tool":
                out.append({"role": "tool", "tool_call_id": m["tool_call_id"], "content": m["content"]})
            elif m["role"] == "assistant" and m.get("tool_calls"):
                out.append({"role": "assistant", "content": m.get("content") or None, "tool_calls": [
                    {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.arguments)}}
                    for c in m["tool_calls"]]})
            else:
                out.append({"role": m["role"], "content": m["content"]})
        body: dict[str, Any] = {"model": self.model, "messages": out}
        if "api.openai.com" in self.base_url:
            # OpenAI's own API: newer models take max_completion_tokens, and reasoning models reject temperature.
            body["max_completion_tokens"] = settings.llm_max_output_tokens
            if not self.model.lower().startswith(("gpt-5", "gpt-6", "o1", "o3", "o4")):
                body["temperature"] = 0.2
        else:
            body["max_tokens"] = settings.llm_max_output_tokens
            body["temperature"] = 0.2
        if tools:
            body["tools"] = [{"type": "function", "function": t} for t in tools]
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        data = _post(f"{self.base_url}/chat/completions", body, headers)
        try:
            msg = data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMUnavailable("Malformed response from model") from exc
        calls = []
        for c in msg.get("tool_calls") or []:
            try:
                args = json.loads(c["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {"__invalid_json__": c["function"].get("arguments", "")[:500]}
            calls.append(ToolCall(id=c.get("id", ""), name=c["function"]["name"], arguments=args if isinstance(args, dict) else {}))
        return LLMResponse(text=msg.get("content") or "", tool_calls=calls)


class Anthropic(Provider):
    name = "anthropic"

    def __init__(self, base_url: str, api_key: str, model: str):
        self.base_url, self.api_key, self.model = (base_url or "https://api.anthropic.com").rstrip("/"), api_key, model

    def chat(self, system, messages, tools):
        out: list[dict[str, Any]] = []
        for m in messages:
            if m["role"] == "tool":
                block = {"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"]}
                if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list):
                    out[-1]["content"].append(block)
                else:
                    out.append({"role": "user", "content": [block]})
            elif m["role"] == "assistant" and m.get("tool_calls"):
                content: list[dict] = [{"type": "text", "text": m["content"]}] if m.get("content") else []
                content += [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments} for c in m["tool_calls"]]
                out.append({"role": "assistant", "content": content})
            else:
                out.append({"role": m["role"], "content": m["content"]})
        body = {"model": self.model, "system": system, "messages": out, "max_tokens": settings.llm_max_output_tokens,
                "temperature": 0.2}
        if tools:
            body["tools"] = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in tools]
        headers = {"x-api-key": self.api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"}
        data = _post(f"{self.base_url}/v1/messages", body, headers)
        text, calls = [], []
        for block in data.get("content", []) if isinstance(data, dict) else []:
            if block.get("type") == "text":
                text.append(block.get("text", ""))
            elif block.get("type") == "tool_use":
                calls.append(ToolCall(id=block["id"], name=block["name"], arguments=block.get("input") or {}))
        return LLMResponse(text="\n".join(text).strip(), tool_calls=calls)


def _post(url: str, body: dict, headers: dict) -> dict:
    try:
        r = httpx.post(url, json=body, headers=headers, timeout=settings.llm_timeout_seconds)
    except httpx.HTTPError as exc:
        raise LLMUnavailable(f"Could not reach the model provider ({exc.__class__.__name__})") from exc
    if r.status_code >= 400:
        log.warning("LLM provider error %s: %s", r.status_code, r.text[:300])
        raise LLMUnavailable(f"Model provider returned HTTP {r.status_code}")
    try:
        return r.json()
    except ValueError as exc:
        raise LLMUnavailable("Model provider returned non-JSON") from exc


_override: Provider | None = None


def set_provider_override(p: Provider | None) -> None:
    """Used by tests to inject a fake model."""
    global _override
    _override = p


def get_override() -> Provider | None:
    return _override


def embed_texts(base_url: str, api_key: str, model: str, texts: list[str], batch: int = 64) -> list[list[float]]:
    """Embeddings via the OpenAI-compatible /embeddings endpoint (OpenAI, Ollama /v1, vLLM, LM Studio...)."""
    base = base_url.rstrip("/")
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    vectors: list[list[float]] = []
    for i in range(0, len(texts), batch):
        data = _post(f"{base}/embeddings", {"model": model, "input": texts[i:i + batch]}, headers)
        try:
            rows = sorted(data["data"], key=lambda r: r.get("index", 0))
            vectors.extend([[float(x) for x in r["embedding"]] for r in rows])
        except (KeyError, TypeError, ValueError) as exc:
            raise LLMUnavailable("Malformed embeddings response") from exc
    if len(vectors) != len(texts):
        raise LLMUnavailable("Embeddings response did not match the input")
    return vectors


def get_provider() -> Provider | None:
    if _override is not None:
        return _override
    if not settings.llm_enabled:
        return None
    p = settings.llm_provider
    model = settings.llm_model or DEFAULT_MODELS.get(p, "")
    if p == "anthropic":
        return Anthropic(settings.llm_base_url, settings.llm_api_key, model)
    if p == "ollama":
        prov = OpenAICompatible(settings.llm_base_url or "http://localhost:11434/v1", settings.llm_api_key, model)
        prov.name = "ollama"
        return prov
    if p == "openai":
        return OpenAICompatible(settings.llm_base_url or "https://api.openai.com/v1", settings.llm_api_key, model)
    log.warning("Unknown LLM_PROVIDER %r — AI will use the built-in fallback", p)
    return None
