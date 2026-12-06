"""Fetch public pages for the agent, with the limits from ARCHITECTURE.md section 6.

- Only allowed domains (ajuniorvc.com + external domains linked from the company's ajvc profile).
- Social / newsletter domains are never fetched.
- robots.txt is respected.
- HTML is turned into plain text; scripts and styles are removed.
"""
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

from . import config

DENY_DOMAINS = {
    "linkedin.com",
    "x.com",
    "twitter.com",
    "instagram.com",
    "youtube.com",
    "youtu.be",
    "reddit.com",
    "facebook.com",
    "eepurl.com",
    "campaign-archive.com",
    "framerusercontent.com",
}
BASE_DOMAIN = "ajuniorvc.com"


@dataclass
class HttpResponse:
    status: int
    text: str
    content_type: str
    final_url: str


HttpGet = Callable[[str], HttpResponse]


def default_http_get(url: str) -> HttpResponse:
    r = httpx.get(url, headers={"User-Agent": config.USER_AGENT}, timeout=15, follow_redirects=True)
    return HttpResponse(r.status_code, r.text, r.headers.get("content-type", ""), str(r.url))


def host_of(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def domain_matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def is_denied(url: str) -> bool:
    host = host_of(url)
    return any(domain_matches(host, d) for d in DENY_DOMAINS)


@dataclass
class Page:
    url: str
    status: int
    text: str
    links: list[str]
    final_url: str = ""  # after redirects; "" if unknown


def url_key(url: str) -> str:
    """Key for recognising the same URL written differently. Only rewrites that are equivalent for
    http(s) URLs (RFC 3986 section 6.2.3): lower-case scheme and host, default port dropped,
    empty path is "/", and the #fragment is dropped (never sent to the server).
    "www." and trailing slashes on longer paths are NOT treated as equal here: they can be different
    pages. The agent catches those by comparing page text instead."""
    p = urlparse(url.strip())
    scheme = p.scheme.lower()
    host = (p.hostname or "").lower()
    port = p.port
    netloc = host if port is None or (scheme, port) in {("http", 80), ("https", 443)} else f"{host}:{port}"
    path = p.path or "/"
    return f"{scheme}://{netloc}{path}" + (f"?{p.query}" if p.query else "")


def html_to_text_and_links(html: str, base_url: str) -> tuple[str, list[str]]:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "template"]):
        tag.decompose()
    links: list[str] = []
    for a in soup.find_all("a", href=True):
        href = urljoin(base_url, a["href"]).split("#")[0]
        if href.startswith("http") and href not in links:
            links.append(href)
    lines = [ln.strip() for ln in soup.get_text("\n").splitlines()]
    text = "\n".join(ln for ln in lines if ln)
    return text, links


class FetchError(Exception):
    pass


@dataclass
class Fetcher:
    http_get: HttpGet = default_http_get
    allowed_domains: set[str] = field(default_factory=lambda: {BASE_DOMAIN})
    _robots: dict[str, RobotFileParser] = field(default_factory=dict)

    def allow_links_from_profile(self, links: list[str]) -> list[str]:
        """Allow every external, non-denied domain linked from the ajvc profile page."""
        added = []
        for link in links:
            host = host_of(link)
            if not host or is_denied(link) or domain_matches(host, BASE_DOMAIN):
                continue
            if host not in self.allowed_domains:
                self.allowed_domains.add(host)
                added.append(host)
        return added

    def check_allowed(self, url: str) -> None:
        if not url.startswith(("http://", "https://")):
            raise FetchError("Only http(s) URLs can be fetched.")
        if is_denied(url):
            raise FetchError(f"{host_of(url)} is on the deny list (social/newsletter sites are never fetched).")
        host = host_of(url)
        if not any(domain_matches(host, d) for d in self.allowed_domains):
            raise FetchError(
                f"{host} is not an allowed domain for this run. Allowed: {sorted(self.allowed_domains)}"
            )

    def robots_allows(self, url: str) -> bool:
        parsed = urlparse(url)
        root = f"{parsed.scheme}://{parsed.netloc}"
        if root not in self._robots:
            rp = RobotFileParser()
            try:
                resp = self.http_get(root + "/robots.txt")
                # No robots.txt (or unreadable) means no restrictions, per the usual convention.
                rp.parse(resp.text.splitlines() if resp.status == 200 else [])
            except Exception:
                rp.parse([])
            self._robots[root] = rp
        return self._robots[root].can_fetch(config.USER_AGENT, url)

    def fetch(self, url: str) -> Page:
        self.check_allowed(url)
        if not self.robots_allows(url):
            raise FetchError("robots.txt disallows this URL.")
        try:
            resp = self.http_get(url)
        except Exception as e:  # network errors, timeouts
            raise FetchError(f"Could not fetch: {e.__class__.__name__}") from e
        self.check_allowed(resp.final_url)  # a redirect must not leave the allowed domains
        if resp.status >= 400:
            raise FetchError(f"HTTP {resp.status}")
        if "html" not in resp.content_type.lower():
            raise FetchError(f"Not an HTML page ({resp.content_type or 'unknown type'}).")
        text, links = html_to_text_and_links(resp.text, resp.final_url)
        return Page(url=url, status=resp.status, text=text, links=links, final_url=resp.final_url)
