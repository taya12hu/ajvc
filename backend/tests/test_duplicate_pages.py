"""The same page under a different address must not be fetched or counted twice.
Seen live on 6 Dec 2026: `https://www.dialflo.ai/` and `https://www.dialflo.ai` were both fetched,
and so were `https://entrackr.com/...` and `https://www.entrackr.com/...`, using up the page limit.
Pages here are synthetic TEST pages; only the Dialflo profile fixture is real."""
import json

from sqlalchemy import select

from app.agent import run_agent
from app.fetcher import Fetcher, HttpResponse, url_key
from app.models import AuditLog, Fact, PageSnapshot

from .conftest import DIALFLO_URL, FakeLLM, fake_http_get, tool
from .test_agent import make_run

SITE = "https://www.dialflo.ai/"
TEST_TEXT = "TEST PAGE: Dialflo test sentence used only to check duplicate handling."


def counting_http_get(pages: dict[str, tuple[str, str]], calls: list[str]):
    """pages maps a requested URL to (final URL after redirects, html)."""
    def http_get(url):
        if url.endswith("/robots.txt"):
            return HttpResponse(404, "", "text/plain", url)
        calls.append(url)
        if url in pages:
            final, html = pages[url]
            return HttpResponse(200, html, "text/html", final)
        return fake_http_get(url)
    return http_get


def snapshots(db):
    return [s.url for s in db.scalars(select(PageSnapshot)).all()]


def test_url_key_only_merges_equivalent_urls():
    assert url_key("https://www.dialflo.ai") == url_key("https://www.dialflo.ai/")
    assert url_key("HTTPS://WWW.Dialflo.AI/") == url_key("https://www.dialflo.ai/")
    assert url_key("https://www.dialflo.ai:443/about#team") == url_key("https://www.dialflo.ai/about")
    # These can be different pages, so they are not merged by URL alone.
    assert url_key("https://dialflo.ai/") != url_key("https://www.dialflo.ai/")
    assert url_key("https://www.dialflo.ai/about") != url_key("https://www.dialflo.ai/about/")
    assert url_key("https://www.dialflo.ai/?a=1") != url_key("https://www.dialflo.ai/?a=2")


def test_equivalent_url_is_served_from_the_stored_copy_without_a_new_fetch(db):
    calls: list[str] = []
    http_get = counting_http_get({SITE: (SITE, f"<p>{TEST_TEXT}</p>")}, calls)
    llm = FakeLLM([
        [tool("a", "fetch_page", url=SITE)],
        [tool("b", "fetch_page", url="https://www.dialflo.ai")],
        [tool("c", "finish", not_found=[])],
    ])
    run = run_agent(db, make_run(db).id, llm, Fetcher(http_get=http_get))

    assert run.pages_fetched == 2  # profile + site, not 3
    assert calls.count(SITE) == 1 and "https://www.dialflo.ai" not in calls
    assert snapshots(db).count(SITE) == 1
    again = json.loads(llm.calls[2]["messages"][-1]["content"][0]["content"])
    assert TEST_TEXT in again["text"] and "does not count against the page limit" in again["note"]


def test_same_text_under_another_host_is_not_stored_or_counted_twice(db):
    calls: list[str] = []
    html = f"<p>{TEST_TEXT}</p>"
    http_get = counting_http_get({SITE: (SITE, html), "https://dialflo.ai/": ("https://dialflo.ai/", html)}, calls)
    llm = FakeLLM([
        [tool("a", "fetch_page", url=SITE)],
        [tool("b", "fetch_page", url="https://dialflo.ai/")],
        [tool("c", "finish", not_found=[])],
    ])
    run = run_agent(db, make_run(db).id, llm, Fetcher(http_get=http_get))

    assert run.pages_fetched == 2
    assert snapshots(db).count(SITE) == 1 and "https://dialflo.ai/" not in snapshots(db)
    log = [a for a in db.scalars(select(AuditLog)).all() if a.action == "fetch_duplicate"]
    assert len(log) == 1 and log[0].details["same_as"] == SITE


def test_redirect_to_an_already_fetched_url_is_not_counted_twice(db):
    calls: list[str] = []
    http_get = counting_http_get({
        SITE: (SITE, f"<p>{TEST_TEXT}</p>"),
        # Different text on purpose: the redirect alone must be enough to recognise it.
        "https://dialflo.ai/": (SITE, "<p>TEST PAGE with slightly different text after a redirect.</p>"),
    }, calls)
    llm = FakeLLM([
        [tool("a", "fetch_page", url=SITE)],
        [tool("b", "fetch_page", url="https://dialflo.ai/")],
        [tool("c", "fetch_page", url="https://dialflo.ai/")],  # now known: no request at all
        [tool("d", "finish", not_found=[])],
    ])
    run = run_agent(db, make_run(db).id, llm, Fetcher(http_get=http_get))
    assert run.pages_fetched == 2
    assert calls.count("https://dialflo.ai/") == 1


def test_different_pages_are_still_fetched_and_counted(db):
    calls: list[str] = []
    http_get = counting_http_get({
        SITE: (SITE, f"<p>{TEST_TEXT}</p>"),
        "https://www.dialflo.ai/about": ("https://www.dialflo.ai/about", "<p>TEST PAGE: a different page.</p>"),
    }, calls)
    llm = FakeLLM([
        [tool("a", "fetch_page", url=SITE)],
        [tool("b", "fetch_page", url="https://www.dialflo.ai/about")],
        [tool("c", "finish", not_found=[])],
    ])
    run = run_agent(db, make_run(db).id, llm, Fetcher(http_get=http_get))
    assert run.pages_fetched == 3


def test_asking_for_the_profile_page_again_points_back_to_it(db):
    llm = FakeLLM([
        [tool("a", "fetch_page", url=DIALFLO_URL.replace("www.ajuniorvc.com", "WWW.AJUNIORVC.COM") + "#team")],
        [tool("b", "finish", not_found=[])],
    ])
    run = run_agent(db, make_run(db).id, llm, Fetcher(http_get=fake_http_get))
    assert run.pages_fetched == 1
    assert "already in this conversation" in json.dumps(llm.calls[1]["messages"][-1])


def test_fact_source_written_differently_is_matched_to_the_stored_page(db):
    http_get = counting_http_get({SITE: (SITE, f"<p>{TEST_TEXT}</p>")}, [])
    llm = FakeLLM([
        [tool("a", "fetch_page", url=SITE)],
        [tool("b", "record_fact", field="what_they_do", value="Dialflo test sentence",
              source_url="https://www.dialflo.ai", quote="Dialflo test sentence used only to check")],
        [tool("c", "finish", not_found=[])],
    ])
    run_agent(db, make_run(db).id, llm, Fetcher(http_get=http_get))
    fact = db.scalar(select(Fact))
    assert fact.status == "pending" and fact.source_url == SITE and fact.snapshot_id is not None
