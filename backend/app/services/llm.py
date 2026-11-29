"""Client for the locally running Ollama server (Gemma 3 4B + nomic-embed-text).

All calls go to localhost, so no patient data leaves the machine.
"""
from __future__ import annotations

import json
from typing import Any

import httpx

from ..config import settings


class LLMError(RuntimeError):
    pass


class OllamaClient:
    def __init__(self, base_url: str | None = None, model: str | None = None, embed_model: str | None = None,
                 timeout: float = 120.0):
        self.base_url = (base_url or settings.ollama_url).rstrip("/")
        self.model = model or settings.llm_model
        self.embed_model = embed_model or settings.embed_model
        self.http = httpx.Client(timeout=timeout)

    # ---------------------------------------------------------------- embeddings
    def embed(self, texts: list[str], kind: str = "document") -> list[list[float]]:
        """nomic-embed-text expects task prefixes: 'search_document: ' / 'search_query: '."""
        prefix = "search_query: " if kind == "query" else "search_document: "
        try:
            r = self.http.post(f"{self.base_url}/api/embed",
                               json={"model": self.embed_model, "input": [prefix + t for t in texts]})
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise LLMError(f"Embedding request to Ollama failed: {e}") from e
        return r.json()["embeddings"]

    # ---------------------------------------------------------------- generation
    def chat(self, system: str, user: str, json_schema: dict | None = None, temperature: float = 0.1) -> str:
        body: dict[str, Any] = {
            "model": self.model, "stream": False,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "options": {"temperature": temperature, "num_ctx": 8192},
        }
        if json_schema is not None:
            body["format"] = json_schema  # Ollama structured outputs
        try:
            r = self.http.post(f"{self.base_url}/api/chat", json=body)
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise LLMError(f"Generation request to Ollama failed: {e}") from e
        return r.json()["message"]["content"]

    def chat_json(self, system: str, user: str, json_schema: dict) -> dict:
        raw = self.chat(system, user, json_schema=json_schema, temperature=0.0)
        try:
            return json.loads(raw)
        except json.JSONDecodeError as e:
            raise LLMError(f"Model did not return valid JSON: {raw[:200]}") from e

    def health(self) -> dict:
        try:
            r = self.http.get(f"{self.base_url}/api/tags", timeout=3)
            names = [m["name"] for m in r.json().get("models", [])]
            return {"ok": True, "models": names,
                    "llm_ready": any(n.startswith(self.model) for n in names),
                    "embed_ready": any(n.startswith(self.embed_model) for n in names)}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)}


_client: OllamaClient | None = None


def get_llm() -> OllamaClient:
    global _client
    if _client is None:
        _client = OllamaClient()
    return _client
