"""All settings in one place. Everything comes from the environment, with safe defaults."""
from __future__ import annotations

import os

DB_PATH = os.environ.get("DB_PATH", "market_news.db")

# The feed protocol says to send this header. It is part of the feed contract, not sample data.
FEED_API_KEY = os.environ.get("FEED_API_KEY", "demo-key")

# Inside Docker, "localhost" is the container, not the machine running the feed. When set (the
# compose file sets it), a feed_url pointing at localhost/127.0.0.1 is rewritten to this host name.
FEED_LOCALHOST_ALIAS = os.environ.get("FEED_LOCALHOST_ALIAS", "").strip()

# Model keys are read only from the environment, never from files. No key = rules mode.
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "").strip()

# Feed client behaviour.
MAX_ATTEMPTS = int(os.environ.get("FEED_MAX_ATTEMPTS", "6"))   # tries per request
BASE_TIMEOUT = float(os.environ.get("FEED_BASE_TIMEOUT", "5"))  # seconds; grows with each attempt
MAX_TIMEOUT = 20.0
BACKOFF_BASE = 0.5       # seconds; doubles each retry
BACKOFF_CAP = 8.0
RETRY_AFTER_CAP = 30.0   # never sleep longer than this because a server asked us to
MAX_PAGES = 10_000       # hard stop against a feed that never ends

# ---- model mode -----------------------------------------------------------------------------------
# EXTRACTOR: "auto" (model if a key exists, else rules) | "rules" | "llm"
EXTRACTOR = os.environ.get("EXTRACTOR", "auto").strip().lower()
LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "").strip().lower()      # force "gemini" or "openai"
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "").strip().rstrip("/")  # for tests / proxies
LLM_TIMEOUT = float(os.environ.get("LLM_TIMEOUT", "30"))               # seconds per HTTP call
LLM_MAX_ATTEMPTS = int(os.environ.get("LLM_MAX_ATTEMPTS", "4"))
LLM_WORKERS = int(os.environ.get("LLM_WORKERS", "4"))                  # parallel article calls
LLM_BUDGET_SECONDS = float(os.environ.get("LLM_BUDGET_SECONDS", "75")) # after this, remaining articles use rules
LLM_CHAT_ENABLED = os.environ.get("LLM_CHAT_ENABLED", "1") != "0"
