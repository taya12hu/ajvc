import pytest

from app.fetcher import Fetcher, FetchError

from .conftest import DIALFLO_URL, fake_http_get


def test_profile_page_text_and_links():
    page = Fetcher(http_get=fake_http_get).fetch(DIALFLO_URL)
    assert "Dialflo builds human-like AI voice agents" in page.text
    assert "should be stripped" not in page.text  # <script> removed
    assert "https://www.dialflo.ai/" in page.links


def test_refuses_domains_not_allowed():
    f = Fetcher(http_get=fake_http_get)
    with pytest.raises(FetchError, match="not an allowed domain"):
        f.fetch("https://www.dialflo.ai/")


def test_profile_links_allow_company_and_news_but_not_social():
    f = Fetcher(http_get=fake_http_get)
    page = f.fetch(DIALFLO_URL)
    added = f.allow_links_from_profile(page.links)
    assert "dialflo.ai" in added
    assert "entrackr.com" in added
    assert not any("linkedin" in d for d in f.allowed_domains)
    with pytest.raises(FetchError, match="deny list"):
        f.fetch("https://www.linkedin.com/company/dialflo/")


def test_http_errors_are_reported():
    f = Fetcher(http_get=fake_http_get)
    f.allowed_domains.add("dialflo.ai")
    with pytest.raises(FetchError, match="HTTP 503"):
        f.fetch("https://www.dialflo.ai/")


def test_robots_disallow_is_respected():
    from app.fetcher import HttpResponse

    def get(url):
        if url.endswith("/robots.txt"):
            return HttpResponse(200, "User-agent: *\nDisallow: /", "text/plain", url)
        return HttpResponse(200, "<p>hi</p>", "text/html", url)

    with pytest.raises(FetchError, match="robots.txt"):
        Fetcher(http_get=get).fetch(DIALFLO_URL)
