"""Minimal, dependency-free client for Gemini or OpenAI that returns parsed JSON.

Keys come from the environment only (GEMINI_API_KEY / OPENAI_API_KEY) and are sent in headers,
never put in URLs or logs. Every failure becomes LLMError so callers can fall back to rules.
"""
from __future__ import annotations

import json
import logging
import random
import re
import threading
import time
from typing import Optional

import requests

from . import config

log = logging.getLogger("llm")


class LLMError(Exception):
    pass


_stats_lock = threading.Lock()
STATS = {"calls": 0, "failures": 0, "retries": 0, "prompt_tokens": 0, "completion_tokens": 0, "seconds": 0.0}


def _bump(**kw) -> None:
    with _stats_lock:
        for k, v in kw.items():
            STATS[k] += v


def provider() -> Optional[str]:
    if config.LLM_PROVIDER in ("gemini", "openai"):
        wanted = config.GEMINI_API_KEY if config.LLM_PROVIDER == "gemini" else config.OPENAI_API_KEY
        return config.LLM_PROVIDER if wanted else None
    if config.GEMINI_API_KEY:
        return "gemini"
    if config.OPENAI_API_KEY:
        return "openai"
    return None


def available() -> bool:
    return provider() is not None


def model_name() -> str:
    return config.GEMINI_MODEL if provider() == "gemini" else config.OPENAI_MODEL


def _strip_fences(text: str) -> str:
    text = text.strip()
    match = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.S)
    return match.group(1) if match else text


def generate_json(system: str, user: str, deadline: Optional[float] = None) -> dict:
    """One model call that must return a JSON object. Retries 429/5xx/timeouts with backoff."""
    which = provider()
    if which is None:
        raise LLMError("no model key configured")
    started = time.time()
    last = "unknown"
    for attempt in range(1, config.LLM_MAX_ATTEMPTS + 1):
        if deadline is not None and time.time() >= deadline:
            raise LLMError("time budget exhausted")
        delay: Optional[float] = None
        try:
            _bump(calls=1)
            response = _post(which, system, user)
            if response.status_code == 429:
                try:
                    delay = min(float(response.headers.get("Retry-After", "2")), 20.0)
                except ValueError:
                    delay = 2.0
                last = "429 rate limited"
            elif response.status_code >= 500:
                last = "HTTP %d" % response.status_code
            elif response.status_code >= 400:
                raise LLMError("model API rejected the request (HTTP %d)" % response.status_code)
            else:
                payload = response.json()
                text, usage = _unpack(which, payload)
                _bump(prompt_tokens=usage[0], completion_tokens=usage[1], seconds=time.time() - started)
                try:
                    data = json.loads(_strip_fences(text))
                except ValueError:
                    raise LLMError("model returned invalid JSON")
                if not isinstance(data, dict):
                    raise LLMError("model JSON is not an object")
                return data
        except (requests.Timeout, requests.ConnectionError) as exc:
            last = type(exc).__name__
        except LLMError:
            _bump(failures=1)
            raise
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            last = "unexpected response shape (%s)" % type(exc).__name__
        if attempt == config.LLM_MAX_ATTEMPTS:
            break
        _bump(retries=1)
        wait = delay if delay is not None else min(0.8 * 2 ** (attempt - 1), 8.0) * random.uniform(1.0, 1.25)
        time.sleep(wait)
    _bump(failures=1)
    raise LLMError("gave up after %d attempts (%s)" % (config.LLM_MAX_ATTEMPTS, last))


def _post(which: str, system: str, user: str) -> requests.Response:
    if which == "gemini":
        base = config.LLM_BASE_URL or "https://generativelanguage.googleapis.com"
        return requests.post(
            "%s/v1beta/models/%s:generateContent" % (base, config.GEMINI_MODEL),
            headers={"x-goog-api-key": config.GEMINI_API_KEY, "Content-Type": "application/json"},
            json={"systemInstruction": {"parts": [{"text": system}]},
                  "contents": [{"role": "user", "parts": [{"text": user}]}],
                  "generationConfig": {"temperature": 0, "maxOutputTokens": 2048,
                                 "responseMimeType": "application/json"}},
            timeout=config.LLM_TIMEOUT)
    base = config.LLM_BASE_URL or "https://api.openai.com"
    return requests.post(
        "%s/v1/chat/completions" % base,
        headers={"Authorization": "Bearer " + config.OPENAI_API_KEY, "Content-Type": "application/json"},
        json={"model": config.OPENAI_MODEL, "temperature": 0, "response_format": {"type": "json_object"},
              "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
        timeout=config.LLM_TIMEOUT)


def _unpack(which: str, payload: dict):
    if which == "gemini":
        parts = payload["candidates"][0]["content"]["parts"]
        # newer models may return several parts (some are "thoughts"); the answer is the non-thought text
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought"))
        if not text:
            raise KeyError("no text in response")
        usage = payload.get("usageMetadata", {})
        return text, (int(usage.get("promptTokenCount", 0)), int(usage.get("candidatesTokenCount", 0)))
    text = payload["choices"][0]["message"]["content"]
    usage = payload.get("usage", {})
    return text, (int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0)))
