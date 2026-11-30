"""Model providers: OpenAI (from the starter) plus Anthropic Claude.

Choose with LLM_PROVIDER=openai|anthropic in .env. If LLM_PROVIDER is not set,
OpenAI is used when OPENAI_API_KEY exists, otherwise Anthropic when
ANTHROPIC_API_KEY exists. Keys are never printed or logged.
"""

from __future__ import annotations

import os

import httpx

from examples.llm.providers import ProviderError, provider_from_env as openai_from_env

DEFAULT_ANTHROPIC_MODEL = "claude-haiku-5-5"


class AnthropicProvider:
    """Claude Messages API; a forced tool call returns JSON matching the schema."""

    def __init__(self, api_key: str, model: str = DEFAULT_ANTHROPIC_MODEL, timeout: float = 60.0) -> None:
        self.model = model
        self._http = httpx.Client(
            base_url="https://api.anthropic.com",
            headers={"x-api-key": api_key, "anthropic-version": "2023-06-01"},
            timeout=timeout,
        )

    def __repr__(self) -> str:
        return f"AnthropicProvider(model={self.model!r})"

    def complete_structured(self, messages: list[dict], schema_name: str, schema: dict, *, timeout: float | None = None) -> dict:
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        convo = [{"role": m["role"], "content": m["content"]} for m in messages if m["role"] != "system"]
        # Merge consecutive user turns (a retry appends a second user message).
        merged: list[dict] = []
        for m in convo:
            if merged and merged[-1]["role"] == m["role"]:
                merged[-1]["content"] += "\n\n" + m["content"]
            else:
                merged.append(dict(m))
        body = {
            "model": self.model,
            "max_tokens": 1024,
            "system": system,
            "messages": merged,
            "tools": [{"name": schema_name, "description": "Submit your decision.", "input_schema": schema}],
            "tool_choice": {"type": "tool", "name": schema_name},
        }
        extra = {"timeout": timeout} if timeout is not None else {}
        try:
            response = self._http.post("/v1/messages", json=body, **extra)
        except httpx.HTTPError as exc:
            raise ProviderError(f"Anthropic request failed ({type(exc).__name__})") from None
        if response.status_code != 200:
            raise ProviderError(f"Anthropic request failed (HTTP {response.status_code})")
        try:
            blocks = response.json()["content"]
        except (ValueError, KeyError, TypeError):
            raise ProviderError("Anthropic response had no content") from None
        for block in blocks:
            if block.get("type") == "tool_use" and isinstance(block.get("input"), dict):
                return block["input"]
        raise ProviderError("Anthropic reply had no tool call")


def provider_from_env(model: str | None = None):
    """Build the provider from .env. `model` overrides OPENAI_MODEL / ANTHROPIC_MODEL."""
    choice = (os.environ.get("LLM_PROVIDER") or "").strip().lower()
    if not choice:
        choice = "openai" if os.environ.get("OPENAI_API_KEY") else ("anthropic" if os.environ.get("ANTHROPIC_API_KEY") else "openai")
    if choice == "anthropic":
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set: add it to .env.")
        return AnthropicProvider(key, model or os.environ.get("ANTHROPIC_MODEL") or DEFAULT_ANTHROPIC_MODEL)
    provider = openai_from_env()
    if model:
        provider.model = model
    return provider
