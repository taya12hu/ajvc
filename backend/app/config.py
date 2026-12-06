import os
from pathlib import Path

from dotenv import load_dotenv

# Read settings from a .env file in the project root (next to README.md) or in backend/.
# Real environment variables win over the file.
_BACKEND = Path(__file__).resolve().parent.parent
for _env in (_BACKEND.parent / ".env", _BACKEND / ".env"):
    if _env.exists():
        load_dotenv(_env, override=False)


def setting(name: str, default: str) -> str:
    """An environment variable, or `default` if it is unset OR empty.
    Docker Compose passes `${VAR:-}` as an empty string when VAR is not set, and a blank line
    like `LLM_MODEL=` in .env does the same; both must mean "use the default"."""
    value = os.getenv(name)
    return value if value and value.strip() else default


def database_url(url: str) -> str:
    """Use the psycopg 3 driver for Postgres URLs written without one.
    Hosts such as Render give "postgresql://..." (or the older "postgres://..."); SQLAlchemy reads
    those as psycopg2, which is not installed. This project uses psycopg 3 (requirements.txt)."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


# SQLite is the default so the project runs with zero setup.
# docker-compose and Render set DATABASE_URL to Postgres.
DATABASE_URL = database_url(setting("DATABASE_URL", "sqlite:///./factbook.db"))

# Which model provider to use: "groq" (default) or "anthropic".
LLM_PROVIDER = setting("LLM_PROVIDER", "groq").lower()

GROQ_API_KEY = setting("GROQ_API_KEY", "")
GROQ_BASE_URL = setting("GROQ_BASE_URL", "https://api.groq.com/openai/v1")
ANTHROPIC_API_KEY = setting("ANTHROPIC_API_KEY", "")

# Model names change over time. Defaults were checked against each provider's docs on 5 Dec 2026.
# Groq: llama-3.3-70b-versatile is listed as supporting tool use and parallel tool use.
_DEFAULT_MODEL = {"groq": "llama-3.3-70b-versatile", "anthropic": "claude-sonnet-5-5"}
LLM_MODEL = setting("LLM_MODEL", _DEFAULT_MODEL.get(LLM_PROVIDER, ""))

MAX_PAGES_PER_RUN = int(setting("MAX_PAGES_PER_RUN", "6"))
MAX_AGENT_TURNS = int(setting("MAX_AGENT_TURNS", "20"))
# A run stops (status "incomplete") after this many turns in a row without a usable tool call.
MAX_BAD_TOOL_TURNS = int(setting("MAX_BAD_TOOL_TURNS", "3"))

# Token budget. Groq's base plan has low tokens-per-minute limits on some models (8K TPM listed
# for several on 5 Dec 2026), and every agent step resends the conversation. So by default with Groq:
# - the model sees at most 6,000 characters of each page (the full text is always stored for the check)
# - besides the ajvc profile page (always kept), only the newest page's text and links stay in the
#   conversation; older pages are replaced by a short note.
_GROQ = LLM_PROVIDER == "groq"
PAGE_TEXT_FOR_MODEL = int(setting("PAGE_TEXT_FOR_MODEL", "6000" if _GROQ else "12000"))
KEEP_FULL_PAGES = int(setting("KEEP_FULL_PAGES", "1" if _GROQ else "99"))

# Largest request the agent sends, in estimated input tokens (0 = no limit). Groq's on-demand plan
# rejects any single request above the model's input-tokens-per-minute limit with HTTP 413
# (seen 6 Dec 2026: 7,000 for qwen/qwen3.8-27b). If a request would be larger, the newest page's
# text and links are shortened for the model (never the ajvc profile page; stored pages stay complete).
MAX_REQUEST_TOKENS = int(setting("MAX_REQUEST_TOKENS", "6000" if _GROQ else "0"))
# For the estimate. Measured on Groq with these pages (6 Dec 2026): ~3.8 chars/token for
# qwen/qwen3.8-27b, ~4.1 for openai/gpt-oss-120b. 3.5 is used so the estimate errs high.
CHARS_PER_TOKEN = float(setting("CHARS_PER_TOKEN", "3.5"))

# Retries when the provider says "too many requests" (HTTP 429).
LLM_MAX_RETRIES = int(setting("LLM_MAX_RETRIES", "5"))
LLM_MAX_WAIT_SECONDS = float(setting("LLM_MAX_WAIT_SECONDS", "60"))

USER_AGENT = "ajvc-fact-book-demo/0.1 (portfolio research demo; respects robots.txt)"

CORS_ORIGINS = setting("CORS_ORIGINS", "http://localhost:3000").split(",")
