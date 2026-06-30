from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import requests


class LLMError(RuntimeError):
    pass


@dataclass(frozen=True)
class LLMConfig:
    enabled: bool = False
    provider: str = "ollama"  # ollama / openai_compatible
    model: str = "llama3.1:8b"
    base_url: str = "http://localhost:11434"
    api_key_env: str = ""
    timeout_seconds: int = 60
    temperature: float = 0.0


def load_llm_config(cfg: dict[str, Any] | None) -> LLMConfig:
    cfg = cfg or {}
    return LLMConfig(
        enabled=bool(cfg.get("enabled", False)),
        provider=str(cfg.get("provider", "ollama")),
        model=str(cfg.get("model", "llama3.1:8b")),
        base_url=str(cfg.get("base_url", "http://localhost:11434")).rstrip("/"),
        api_key_env=str(cfg.get("api_key_env", "")),
        timeout_seconds=int(cfg.get("timeout_seconds", 60)),
        temperature=float(cfg.get("temperature", 0.0)),
    )


class LLMClient:
    def __init__(self, cfg: LLMConfig) -> None:
        self.cfg = cfg

    def chat(self, messages: list[dict[str, str]], *, temperature: float | None = None) -> str:
        if not self.cfg.enabled:
            raise LLMError("LLM is disabled. Set runtime.llm.enabled=true in APIs.yaml.")
        if self.cfg.provider == "ollama":
            return self._chat_ollama(messages, temperature=temperature)
        if self.cfg.provider == "openai_compatible":
            return self._chat_openai_compatible(messages, temperature=temperature)
        raise LLMError(f"Unsupported LLM provider: {self.cfg.provider}")

    def _chat_ollama(self, messages: list[dict[str, str]], *, temperature: float | None = None) -> str:
        url = f"{self.cfg.base_url}/api/chat"
        payload = {
            "model": self.cfg.model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": self.cfg.temperature if temperature is None else temperature},
        }
        resp = requests.post(url, json=payload, timeout=self.cfg.timeout_seconds)
        resp.raise_for_status()
        data = resp.json()
        message = data.get("message") or {}
        content = message.get("content") or data.get("response")
        if not content:
            raise LLMError(f"Empty Ollama response: {data}")
        return str(content)

    def _chat_openai_compatible(self, messages: list[dict[str, str]], *, temperature: float | None = None) -> str:
        url = f"{self.cfg.base_url}/v1/chat/completions"
        headers = {"Content-Type": "application/json"}
        api_key = os.getenv(self.cfg.api_key_env) if self.cfg.api_key_env else ""
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        payload = {
            "model": self.cfg.model,
            "messages": messages,
            "temperature": self.cfg.temperature if temperature is None else temperature,
        }
        resp = requests.post(url, json=payload, headers=headers, timeout=self.cfg.timeout_seconds)
        resp.raise_for_status()
        data = resp.json()
        try:
            return str(data["choices"][0]["message"]["content"])
        except Exception as exc:
            raise LLMError(f"Unexpected OpenAI-compatible response: {data}") from exc
