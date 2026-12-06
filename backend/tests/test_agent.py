import json

from sqlalchemy import select

from app import config
from app.agent import run_agent
from app.fetcher import Fetcher
from app.llm import ToolCallError
from app.models import AuditLog, Company, Fact, Run

from .conftest import DIALFLO_URL, FakeLLM, fake_http_get, tool

REAL_WHAT = ("Dialflo builds human-like AI voice agents that automate high-volume calling "
             "for recruitment, logistics, and D2C businesses.")


def make_run(db, slug="dialflo"):
    c = db.scalar(select(Company).where(Company.slug == slug))
    run = Run(company_id=c.id, status="queued")
    db.add(run)
    db.commit()
    return run


def test_agent_keeps_grounded_facts_and_rejects_made_up_ones(db):
    llm = FakeLLM([
        [
            tool("t1", "record_fact", field="what_they_do",
                 value="AI voice agents that automate high-volume calling for recruitment, logistics and D2C",
                 source_url=DIALFLO_URL, quote=REAL_WHAT),
            tool("t2", "record_fact", field="founder", value="Abhishek Kumar - Founder",
                 source_url=DIALFLO_URL, quote="Abhishek Kumar is an IIT Kharagpur '16 graduate"),
            # A made-up fact: the page says 2024, not 2021.
            tool("t3", "record_fact", field="founded_year", value="2021",
                 source_url=DIALFLO_URL, quote="In 2021, he founded Dialflo"),
            tool("t4", "record_fact", field="founded_year", value="2024",
                 source_url=DIALFLO_URL, quote="In 2024, he founded Dialflo to build voice-first AI agents"),
            tool("t5", "fetch_page", url="https://www.linkedin.com/company/dialflo/"),
            tool("t6", "fetch_page", url="https://www.dialflo.ai/"),
        ],
        [tool("t7", "finish", not_found=["open_role", "product", "not_a_field"])],
    ])
    run = run_agent(db, make_run(db).id, llm, Fetcher(http_get=fake_http_get))

    assert run.status == "done"
    assert run.pages_fetched == 1  # only the profile page; LinkedIn refused, company site returned 503
    assert run.not_found == ["open_role", "product"]

    facts = {(f.field, f.value): f for f in db.scalars(select(Fact)).all()}
    assert facts[("what_they_do", "AI voice agents that automate high-volume calling for recruitment, logistics and D2C")].status == "pending"
    assert facts[("founder", "Abhishek Kumar - Founder")].status == "pending"
    assert facts[("founded_year", "2021")].status == "auto_rejected"
    assert facts[("founded_year", "2024")].status == "pending"

    # The model was told why the fetches failed, not silently ignored.
    tool_results = llm.calls[1]["messages"][-1]["content"]
    texts = " ".join(r["content"] for r in tool_results)
    assert "deny list" in texts and "HTTP 503" in texts

    actions = [a.action for a in db.scalars(select(AuditLog)).all()]
    for expected in ["run_started", "fetch_page", "record_fact", "fetch_refused", "run_finished"]:
        assert expected in actions


def test_duplicate_facts_are_not_stored_twice(db):
    q = "In 2024, he founded Dialflo to build voice-first AI agents"
    llm = FakeLLM([
        [tool("a", "record_fact", field="founded_year", value="2024", source_url=DIALFLO_URL, quote=q),
         tool("b", "record_fact", field="founded_year", value="2024", source_url=DIALFLO_URL, quote=q)],
        [tool("c", "finish", not_found=[])],
    ])
    run_agent(db, make_run(db).id, llm, Fetcher(http_get=fake_http_get))
    assert len(db.scalars(select(Fact)).all()) == 1


def test_run_without_finish_is_marked_incomplete(db):
    # The fake model never calls a tool, so the run gives up after MAX_BAD_TOOL_TURNS turns.
    llm = FakeLLM([[{"type": "text", "text": "I am done."}]])
    run = run_agent(db, make_run(db).id, llm, Fetcher(http_get=fake_http_get))
    assert run.status == "incomplete" and run.error
    assert len(llm.calls) == config.MAX_BAD_TOOL_TURNS


def test_every_turn_requires_a_tool_call(db):
    llm = FakeLLM([[tool("a", "finish", not_found=[])]])
    run_agent(db, make_run(db).id, llm, Fetcher(http_get=fake_http_get))
    assert llm.calls[0]["tool_choice"] == "any"


def test_text_reply_gets_a_reminder_and_the_run_can_still_finish(db):
    llm = FakeLLM([
        [{"type": "text", "text": "I have recorded everything."}],
        [tool("a", "finish", not_found=["open_role"])],
    ])
    run = run_agent(db, make_run(db).id, llm, Fetcher(http_get=fake_http_get))
    assert run.status == "done" and run.not_found == ["open_role"]
    assert "Reply with a tool call" in json.dumps(llm.calls[1]["messages"][-1])
    actions = [a.action for a in db.scalars(select(AuditLog)).all()]
    assert "no_tool_call" in actions


def test_rejected_tool_call_is_explained_to_the_model_and_the_run_can_still_finish(db):
    detail = "parameters for tool finish did not match schema: missing properties: 'not_found'"
    llm = FakeLLM([
        ToolCallError("Groq API error 400", detail),
        [tool("a", "finish", not_found=[])],
    ])
    run = run_agent(db, make_run(db).id, llm, Fetcher(http_get=fake_http_get))
    assert run.status == "done" and run.error is None
    last_user = json.dumps(llm.calls[1]["messages"][-1])
    assert "rejected and not run" in last_user and "missing properties" in last_user
    actions = [a.action for a in db.scalars(select(AuditLog)).all()]
    assert "invalid_tool_call" in actions


def test_repeated_rejected_tool_calls_end_the_run_as_incomplete_not_failed(db):
    q = "In 2024, he founded Dialflo to build voice-first AI agents"
    llm = FakeLLM([[tool("a", "record_fact", field="founded_year", value="2024", source_url=DIALFLO_URL, quote=q)]]
                  + [ToolCallError("Groq API error 400", "bad call")] * config.MAX_BAD_TOOL_TURNS)
    run = run_agent(db, make_run(db).id, llm, Fetcher(http_get=fake_http_get))
    assert run.status == "incomplete"
    # The fact recorded before the bad calls is kept for review.
    assert db.scalar(select(Fact).where(Fact.field == "founded_year")).status == "pending"


def test_last_turn_forces_finish(db, monkeypatch):
    monkeypatch.setattr(config, "MAX_AGENT_TURNS", 3)
    llm = FakeLLM([
        [tool("a", "fetch_page", url="https://www.linkedin.com/company/dialflo/")],
        [tool("b", "fetch_page", url="https://www.dialflo.ai/")],
        [tool("c", "finish", not_found=["news"])],
    ])
    run = run_agent(db, make_run(db).id, llm, Fetcher(http_get=fake_http_get))
    assert [c["tool_choice"] for c in llm.calls] == ["any", "any", "finish"]
    assert "This is your last turn" in json.dumps(llm.calls[2]["messages"][-1])
    assert run.status == "done" and run.not_found == ["news"]


def test_failed_profile_fetch_marks_run_failed(db):
    llm = FakeLLM([])
    run = run_agent(db, make_run(db, "slayd").id, llm, Fetcher(http_get=fake_http_get))
    assert run.status == "failed" and "HTTP 503" in run.error
