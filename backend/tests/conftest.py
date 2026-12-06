"""Shared test setup: in-memory database, fake model, fake HTTP.

The only real web content used is the Dialflo profile fixture (see the note inside that file).
Any other URL returns an error, so tests never depend on made-up page content.
"""
import copy
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.fetcher import HttpResponse
from app.llm import LLMResponse
from app.seed import seed

FIXTURES = Path(__file__).parent / "fixtures"
DIALFLO_URL = "https://www.ajuniorvc.com/portfolio-companies/dialflo"


@pytest.fixture
def session_factory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    from app import models  # noqa: F401

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        seed(db)
    return factory


@pytest.fixture
def db(session_factory):
    with session_factory() as s:
        yield s


def fake_http_get(url: str) -> HttpResponse:
    if url.endswith("/robots.txt"):
        return HttpResponse(404, "", "text/plain", url)
    if url == DIALFLO_URL:
        html = (FIXTURES / "dialflo_profile.html").read_text(encoding="utf-8")
        return HttpResponse(200, html, "text/html; charset=utf-8", url)
    return HttpResponse(503, "", "text/html", url)


class FakeLLM:
    """Returns scripted responses in order. Records what it was sent.
    A script item that is an exception is raised instead of returned."""

    model = "fake-model"

    def __init__(self, script: list):
        self.script = list(script)
        self.calls: list[dict] = []

    def complete(self, system, messages, tools=None, max_tokens=2048, tool_choice="auto"):
        self.calls.append(copy.deepcopy({"system": system, "messages": messages, "tools": tools,
                                         "tool_choice": tool_choice}))
        content = self.script.pop(0) if self.script else [{"type": "text", "text": "done"}]
        if isinstance(content, Exception):
            raise content
        return LLMResponse(content, "tool_use" if any(b["type"] == "tool_use" for b in content) else "end_turn")


def tool(id_: str, name: str, **inp) -> dict:
    return {"type": "tool_use", "id": id_, "name": name, "input": inp}
