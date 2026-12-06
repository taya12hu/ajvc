import pytest
from fastapi.testclient import TestClient

from app import main
from app.ask import NOT_FOUND
from app.fetcher import Fetcher

from .conftest import DIALFLO_URL, FakeLLM, fake_http_get, tool

QUOTE = "In 2024, he founded Dialflo to build voice-first AI agents"


@pytest.fixture
def make_client(session_factory):
    def _make(llm):
        main.app.dependency_overrides = {
            main.get_session_factory: lambda: session_factory,
            main.get_llm: lambda: llm,
            main.get_fetcher_factory: lambda: (lambda: Fetcher(http_get=fake_http_get)),
        }
        return TestClient(main.app)  # not used as a context manager, so the real DB is never touched
    yield _make
    main.app.dependency_overrides = {}


def run_dialflo(client):
    r = client.post("/companies/dialflo/runs")
    assert r.status_code == 202
    return client.get(f"/runs/{r.json()['id']}").json()


def test_companies_seeded(make_client):
    c = make_client(FakeLLM([]))
    companies = c.get("/companies").json()
    assert len(companies) == 25
    assert {x["slug"] for x in companies} >= {"dialflo", "handy-panda", "chop"}


def test_run_review_and_ask_flow(make_client):
    llm = FakeLLM([
        [tool("a", "record_fact", field="founded_year", value="2024", source_url=DIALFLO_URL, quote=QUOTE)],
        [tool("b", "finish", not_found=["open_role"])],
    ])
    c = make_client(llm)
    run = run_dialflo(c)
    assert run["status"] == "done" and run["not_found"] == ["open_role"]

    queue = c.get("/review").json()
    assert len(queue) == 1
    fact_id = queue[0]["id"]

    # Before approval, the fact book has nothing to answer from.
    assert c.post("/ask", json={"question": "When was Dialflo founded?"}).json()["answer"] == NOT_FOUND

    assert c.post(f"/facts/{fact_id}/approve").json()["status"] == "approved"
    assert c.post(f"/facts/{fact_id}/approve").status_code == 409  # cannot review twice

    company = c.get("/companies/dialflo").json()
    assert [f["value"] for f in company["approved_facts"]] == ["2024"]

    # Ask: a citation to a fact that does not exist is removed by code.
    llm.script = [[{"type": "text", "text": f"Dialflo was founded in 2024 [F{fact_id}] [F999]."}]]
    ans = c.post("/ask", json={"question": "When was Dialflo founded?"}).json()
    assert [x["id"] for x in ans["citations"]] == [fact_id]
    assert ans["removed_citations"] == [999]
    assert "[F999]" not in ans["answer"]

    # Ask: an answer with no valid citation is not shown.
    llm.script = [[{"type": "text", "text": "Dialflo has 50 employees."}]]
    ans = c.post("/ask", json={"question": "How big is Dialflo?"}).json()
    assert ans["answer"] == NOT_FOUND and ans["note"]

    snap = c.get(f"/snapshots/{queue[0]['snapshot_id']}").json()
    assert QUOTE.split(" to ")[0] in snap["text"]

    actions = {a["action"] for a in c.get("/audit").json()}
    assert {"run_requested", "fact_approved", "ask"} <= actions


def test_reject(make_client):
    llm = FakeLLM([
        [tool("a", "record_fact", field="founded_year", value="2024", source_url=DIALFLO_URL, quote=QUOTE)],
        [tool("b", "finish", not_found=[])],
    ])
    c = make_client(llm)
    run_dialflo(c)
    fid = c.get("/review").json()[0]["id"]
    assert c.post(f"/facts/{fid}/reject").json()["status"] == "rejected"
    assert c.get("/companies/dialflo").json()["approved_facts"] == []
