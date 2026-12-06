"""Groq client tests with mocked HTTP. The workspace these were written in cannot reach Groq,
so these check the request/response conversion against the format in Groq's docs, not a live call."""
import json

import httpx
import pytest
from sqlalchemy import select

from app import config
from app.agent import AgentRun, run_agent
from app.fetcher import Fetcher, HttpResponse
from app.llm import GroqLLM, LLMError, ToolCallError
from app.models import PageSnapshot

from .conftest import DIALFLO_URL, FakeLLM, fake_http_get, tool
from .test_agent import make_run

TOOLS = [{"name": "finish", "description": "End", "input_schema": {"type": "object", "properties": {}}}]


def groq_with(handler, sleeps=None):
    return GroqLLM(model="test-model", api_key="test-key", transport=httpx.MockTransport(handler),
                   sleep=(sleeps.append if sleeps is not None else (lambda s: None)))


def ok(message):
    return httpx.Response(200, json={"choices": [{"message": message, "finish_reason": "tool_calls"}]})


def test_request_format_and_tool_call_parsing():
    sent = {}

    def handler(req: httpx.Request):
        sent["url"] = str(req.url)
        sent["auth"] = req.headers["authorization"]
        sent["body"] = json.loads(req.content)
        return ok({"role": "assistant", "content": None, "tool_calls": [
            {"id": "call_1", "type": "function", "function": {"name": "finish", "arguments": '{"not_found": []}'}},
            {"id": "call_2", "type": "function", "function": {"name": "finish", "arguments": "not json"}},
        ]})

    messages = [
        {"role": "user", "content": [{"type": "text", "text": "hi"}]},
        {"role": "assistant", "content": [{"type": "text", "text": "ok"},
                                          {"type": "tool_use", "id": "t1", "name": "fetch_page", "input": {"url": "u"}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "{}"}]},
    ]
    resp = groq_with(handler).complete("SYS", messages, TOOLS)

    assert sent["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert sent["auth"] == "Bearer test-key"
    body = sent["body"]
    assert body["model"] == "test-model"
    assert body["messages"][0] == {"role": "system", "content": "SYS"}
    assert body["messages"][1] == {"role": "user", "content": "hi"}
    assert body["messages"][2]["tool_calls"][0]["function"] == {"name": "fetch_page", "arguments": '{"url": "u"}'}
    assert body["messages"][3] == {"role": "tool", "tool_call_id": "t1", "content": "{}"}
    assert all("name" not in m for m in body["messages"])  # Groq rejects messages[].name
    assert body["tools"][0]["type"] == "function" and body["tools"][0]["function"]["name"] == "finish"

    assert resp.content[0] == {"type": "tool_use", "id": "call_1", "name": "finish", "input": {"not_found": []}}
    assert resp.content[1]["input"] == {"_unparseable_arguments": "not json"}


def test_retries_on_429_using_retry_after():
    calls, sleeps = [], []

    def handler(req):
        calls.append(1)
        if len(calls) < 3:
            return httpx.Response(429, headers={"retry-after": "1.5"}, text="rate limited")
        return ok({"role": "assistant", "content": "done"})

    resp = groq_with(handler, sleeps).complete("S", [{"role": "user", "content": "x"}])
    assert len(calls) == 3 and sleeps == [1.5, 1.5]
    assert resp.content == [{"type": "text", "text": "done"}]


def test_gives_up_with_clear_error():
    def handler(req):
        return httpx.Response(429, headers={"retry-after": "0"})

    with pytest.raises(LLMError, match="rate-limited"):
        groq_with(handler).complete("S", [{"role": "user", "content": "x"}])

    with pytest.raises(LLMError, match="401"):
        groq_with(lambda r: httpx.Response(401, text="invalid key")).complete("S", [{"role": "user", "content": "x"}])


def test_tool_choice_is_sent_in_groq_format():
    sent = []

    def handler(req):
        sent.append(json.loads(req.content)["tool_choice"])
        return ok({"role": "assistant", "content": None, "tool_calls": [
            {"id": "c", "type": "function", "function": {"name": "finish", "arguments": "{}"}}]})

    llm = groq_with(handler)
    msgs = [{"role": "user", "content": "x"}]
    llm.complete("S", msgs, TOOLS)
    llm.complete("S", msgs, TOOLS, tool_choice="any")
    llm.complete("S", msgs, TOOLS, tool_choice="finish")
    assert sent == ["auto", "required", {"type": "function", "function": {"name": "finish"}}]


def test_rejected_tool_call_raises_tool_call_error_with_groqs_explanation():
    # Shape of the real error seen on 6 Dec 2026 (qwen/qwen3.8-27b), shortened.
    body = {"error": {
        "message": "tool call validation failed: parameters for tool finish did not match schema: "
                   "errors: [missing properties: 'not_found']",
        "type": "invalid_request_error", "code": "tool_use_failed",
        "failed_generation": "<tool_call>\n<function=finish>\n<Cat=not_found>\n[]"}}
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(400, json=body)

    with pytest.raises(ToolCallError) as e:
        groq_with(handler).complete("S", [{"role": "user", "content": "x"}], TOOLS, tool_choice="any")
    assert "missing properties: 'not_found'" in e.value.detail
    assert len(calls) == 1  # not re-sent unchanged; the agent tells the model instead


def test_other_400_errors_are_not_treated_as_tool_call_errors():
    def handler(req):
        return httpx.Response(400, json={"error": {"message": "context too long", "code": "context_length_exceeded"}})

    with pytest.raises(LLMError) as e:
        groq_with(handler).complete("S", [{"role": "user", "content": "x"}], TOOLS)
    assert not isinstance(e.value, ToolCallError)


def test_large_newest_page_is_shortened_to_fit_the_request_limit_but_profile_is_not(db, monkeypatch):
    monkeypatch.setattr(config, "MAX_REQUEST_TOKENS", 3000)
    monkeypatch.setattr(config, "CHARS_PER_TOKEN", 3.5)
    big_text = "TEST WORD " * 2000  # synthetic TEST page, far over the limit
    big_links = "".join(f'<a href="https://www.dialflo.ai/test-{i}">x</a>' for i in range(80))

    def http_get(url):
        if url == "https://www.dialflo.ai/blog":
            return HttpResponse(200, f"<p>{big_text}</p>{big_links}", "text/html", url)
        return fake_http_get(url)

    llm = FakeLLM([
        [tool("a", "fetch_page", url="https://www.dialflo.ai/blog")],
        [tool("b", "finish", not_found=[])],
    ])
    run = run_agent(db, make_run(db).id, llm, Fetcher(http_get=http_get))
    assert run.status == "done"

    sent = llm.calls[1]["messages"]
    assert AgentRun._request_chars(sent) <= 3000 * 3.5
    page = json.loads(sent[-1]["content"][0]["content"])
    assert page["truncated"] is True and "Shortened" in page["note"]
    assert 0 < len(page["text"]) < 6000 and 0 < len(page["links"]) < 80
    assert "Dialflo builds human-like AI voice agents" in json.dumps(sent)  # profile untouched
    # The stored snapshot keeps the full page for the quote check.
    assert len(db.scalar(select(PageSnapshot).where(PageSnapshot.url == "https://www.dialflo.ai/blog")).text) > 15000


def test_413_gives_a_clear_message():
    def handler(req):
        return httpx.Response(413, json={"error": {"message": "Request too large ... (ITPM): Limit 7000"}})

    with pytest.raises(LLMError, match="MAX_REQUEST_TOKENS"):
        groq_with(handler).complete("S", [{"role": "user", "content": "x"}])


def test_missing_key_message(monkeypatch):
    monkeypatch.setattr(config, "GROQ_API_KEY", "")
    with pytest.raises(RuntimeError, match="GROQ_API_KEY"):
        GroqLLM()


def test_old_page_text_is_removed_but_the_profile_page_is_kept(db, monkeypatch):
    monkeypatch.setattr(config, "KEEP_FULL_PAGES", 1)

    # Synthetic TEST pages on the company site, used only to check the mechanics of trimming.
    def http_get(url):
        if url == "https://www.dialflo.ai/":
            return HttpResponse(200, '<p>TEST PAGE ONE</p><a href="https://www.dialflo.ai/test-one-link">x</a>',
                                "text/html", url)
        if url == "https://www.dialflo.ai/about":
            return HttpResponse(200, "<p>TEST PAGE TWO</p>", "text/html", url)
        return fake_http_get(url)

    llm = FakeLLM([
        [tool("a", "fetch_page", url="https://www.dialflo.ai/")],
        [tool("b", "fetch_page", url="https://www.dialflo.ai/about")],
        [tool("c", "finish", not_found=[])],
    ])
    run = run_agent(db, make_run(db).id, llm, Fetcher(http_get=http_get))
    assert run.pages_fetched == 3

    second_call = json.dumps(llm.calls[1]["messages"])
    third_call = json.dumps(llm.calls[2]["messages"])
    assert "TEST PAGE ONE" in second_call and "test-one-link" in second_call  # newest page kept in full

    # Profile page: text and links stay for the whole run.
    assert "Dialflo builds human-like AI voice agents" in third_call
    profile_links = Fetcher(http_get=fake_http_get).fetch(DIALFLO_URL).links
    assert profile_links and all(link in third_call for link in profile_links[:80])

    # Older non-profile page: text and links removed; newest page kept.
    assert "TEST PAGE ONE" not in third_call and "test-one-link" not in third_call
    assert "Removed from the conversation to save tokens" in third_call
    assert "TEST PAGE TWO" in third_call
