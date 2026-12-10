"""One place that talks to the local model server (llama.cpp, OpenAI-compatible)."""
import json

import httpx

from sieve.config import get_settings


def complete_json(system: str, user: str, schema: dict, name: str = "out", max_tokens: int = 1500) -> dict:
    s = get_settings()
    body = {
        "model": s.llm_model, "temperature": 0, "max_tokens": max_tokens,
        "chat_template_kwargs": {"enable_thinking": False},   # thinking truncated the JSON before
        "response_format": {"type": "json_schema",
                            "json_schema": {"name": name, "strict": True, "schema": schema}},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }
    r = httpx.post(s.llm_url + "/chat/completions", json=body, timeout=300)
    r.raise_for_status()
    return json.loads(r.json()["choices"][0]["message"]["content"])


def stream_text(system: str, user: str, max_tokens: int = 400, temperature: float = 0.6):
    """Yields the reply piece by piece as the model writes it (free text, for anything shown live)."""
    s = get_settings()
    body = {
        "model": s.llm_model, "temperature": temperature, "max_tokens": max_tokens, "stream": True,
        "chat_template_kwargs": {"enable_thinking": False},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }
    with httpx.stream("POST", s.llm_url + "/chat/completions", json=body, timeout=300) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                return
            delta = json.loads(data)["choices"][0].get("delta", {}).get("content")
            if delta:
                yield delta
