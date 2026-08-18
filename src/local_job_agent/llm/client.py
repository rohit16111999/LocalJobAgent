"""Minimal schema-validated Ollama client."""

from __future__ import annotations

import json
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)


class OllamaError(RuntimeError):
    pass


class OllamaClient:
    def __init__(self, url: str, model: str, timeout: float = 60) -> None:
        self.url = url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def structured(self, prompt: str, schema: type[T]) -> T:
        try:
            response = httpx.post(
                f"{self.url}/api/chat",
                timeout=self.timeout,
                json={
                    "model": self.model,
                    "stream": False,
                    "format": schema.model_json_schema(),
                    "messages": [{"role": "user", "content": prompt}],
                    "options": {"temperature": 0},
                },
            )
            response.raise_for_status()
            content = response.json()["message"]["content"]
            return schema.model_validate(json.loads(content))
        except (httpx.HTTPError, KeyError, ValueError, ValidationError) as error:
            raise OllamaError(f"invalid Ollama response ({type(error).__name__})") from error
