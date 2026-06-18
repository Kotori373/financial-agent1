from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Optional


class OllamaError(RuntimeError):
    pass


class OllamaClient:
    def __init__(self, model: str = "qwen3:1.7b", base_url: str = "http://localhost:11434"):
        self.model = model
        self.base_url = base_url.rstrip("/")

    def chat(self, prompt: str, system_prompt: Optional[str] = None, timeout: int = 120) -> str:
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        body = {
            "model": self.model,
            "stream": False,
            "messages": messages,
        }
        request = urllib.request.Request(
            self.base_url + "/api/chat",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise OllamaError(str(exc)) from exc

        try:
            return payload["message"]["content"]
        except KeyError as exc:
            raise OllamaError("unexpected Ollama response") from exc
