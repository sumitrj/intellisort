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


def stream_think(system: str, user: str, max_tokens: int = 900, temperature: float = 0.4):
    """One call with thinking on. Yields ("thinking", text) as the model reasons and ("answer", text) for its reply.
    The reasoning is the interesting part, so callers show it live as it arrives."""
    s = get_settings()
    body = {
        "model": s.llm_model, "temperature": temperature, "max_tokens": max_tokens, "stream": True,
        "chat_template_kwargs": {"enable_thinking": True},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }
    with httpx.stream("POST", s.llm_url + "/chat/completions", json=body, timeout=600) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                return
            delta = json.loads(data)["choices"][0].get("delta", {})
            if delta.get("reasoning_content"):
                yield "thinking", delta["reasoning_content"]
            if delta.get("content"):
                yield "answer", delta["content"]


def stream_plain(system: str, user: str, max_tokens: int = 600, temperature: float = 0.2):
    """One compact call, thinking off: yields the reply as it streams. cache_prompt lets the server reuse the key-value
    cache of any prompt prefix it already holds (the instructions and criteria are identical in every match, and a
    tie-break call repeats a whole earlier prompt), so only the new tokens are processed."""
    s = get_settings()
    body = {
        "model": s.llm_model, "temperature": temperature, "max_tokens": max_tokens, "stream": True, "cache_prompt": True,
        "chat_template_kwargs": {"enable_thinking": False},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }
    with httpx.stream("POST", s.llm_url + "/chat/completions", json=body, timeout=600) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                return
            delta = json.loads(data)["choices"][0].get("delta", {})
            if delta.get("content"):
                yield delta["content"]


def _json_object(text: str) -> dict:
    """The first JSON object in a reply, tolerating code fences and a line of prose around it."""
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t
        t = t.rsplit("```", 1)[0]
    i, j = t.find("{"), t.rfind("}")
    if i < 0 or j <= i:
        raise ValueError("no JSON object in the reply")
    return json.loads(t[i:j + 1])


def complete_json_fast(system: str, user: str, schema: dict, name: str = "out", max_tokens: int = 1800) -> dict:
    """Same contract as complete_json, but the model writes plain JSON and the reply is checked afterwards instead of
    being forced through a grammar, which is several times slower to decode. A reply that does not parse or does not
    carry every key falls back to the strict grammar, so the result is never worse, only usually faster."""
    s = get_settings()
    keys = list(schema.get("properties", {}))
    ask = (f"{user}\n\nReply with ONE JSON object and nothing else. Its keys are exactly: {json.dumps(keys)}. "
           'Every value is an object {"value": ..., "quote": ...}; use null for both when the CV does not state it.')
    body = {"model": s.llm_model, "temperature": 0, "max_tokens": max_tokens, "cache_prompt": True,
            "chat_template_kwargs": {"enable_thinking": False},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": ask}]}
    try:
        r = httpx.post(s.llm_url + "/chat/completions", json=body, timeout=300)
        r.raise_for_status()
        out = _json_object(r.json()["choices"][0]["message"]["content"])
        if all(isinstance(out.get(k), dict) and {"value", "quote"} <= out[k].keys() for k in keys):
            return {k: out[k] for k in keys}
    except (ValueError, KeyError, httpx.TransportError):
        pass
    return complete_json(system, user, schema, name, max_tokens)
