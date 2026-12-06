"""Settings: an empty environment variable must mean "use the default".
docker-compose.yml passes `LLM_MODEL: ${LLM_MODEL:-}`, which is an empty string when LLM_MODEL
is not set. Before this was handled, the model name was "" and every agent run failed."""
import os
import subprocess
import sys
from pathlib import Path

from app.config import database_url, setting

BACKEND = Path(__file__).resolve().parent.parent


def test_setting_uses_default_when_unset_or_empty(monkeypatch):
    monkeypatch.delenv("FACTBOOK_TEST_SETTING", raising=False)
    assert setting("FACTBOOK_TEST_SETTING", "fallback") == "fallback"
    monkeypatch.setenv("FACTBOOK_TEST_SETTING", "")
    assert setting("FACTBOOK_TEST_SETTING", "fallback") == "fallback"
    monkeypatch.setenv("FACTBOOK_TEST_SETTING", "   ")
    assert setting("FACTBOOK_TEST_SETTING", "fallback") == "fallback"
    monkeypatch.setenv("FACTBOOK_TEST_SETTING", "chosen")
    assert setting("FACTBOOK_TEST_SETTING", "fallback") == "chosen"


def test_empty_values_from_docker_compose_fall_back_to_defaults():
    # The same environment docker-compose gives the backend when the optional variables are unset.
    # Run in a fresh process because config is read once at import time. Variables that are set
    # (even to "") are not overridden by a local .env file.
    env = {**os.environ, "LLM_PROVIDER": "groq", "LLM_MODEL": "", "ANTHROPIC_API_KEY": "",
           "MAX_PAGES_PER_RUN": "", "PAGE_TEXT_FOR_MODEL": ""}
    out = subprocess.run(
        [sys.executable, "-c",
         "from app import config; print(config.LLM_MODEL, config.MAX_PAGES_PER_RUN, config.PAGE_TEXT_FOR_MODEL)"],
        cwd=BACKEND, env=env, capture_output=True, text=True, check=True,
    ).stdout.split()
    assert out == ["llama-3.3-70b-versatile", "6", "6000"]


def test_postgres_urls_from_hosts_use_the_installed_driver():
    # Render's connectionString looks like this (values made up).
    assert database_url("postgresql://u:p@dpg-test-a:5432/db") == "postgresql+psycopg://u:p@dpg-test-a:5432/db"
    assert database_url("postgres://u:p@host/db") == "postgresql+psycopg://u:p@host/db"
    # Already explicit, or not Postgres: unchanged.
    assert database_url("postgresql+psycopg://u:p@db:5432/factbook") == "postgresql+psycopg://u:p@db:5432/factbook"
    assert database_url("sqlite:///./factbook.db") == "sqlite:///./factbook.db"
