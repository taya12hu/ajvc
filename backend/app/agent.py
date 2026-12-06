"""The fact-finding agent for one company.

Flow (ARCHITECTURE.md section 6):
1. Code (not the model) fetches the company's ajvc profile page and allows the external
   domains it links to.
2. The model reads it and may fetch up to MAX_PAGES_PER_RUN pages in total.
3. Every fact the model records goes through the grounding check in code.
4. The model ends by calling finish() with the fields it could not find.
"""
import copy
import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, config
from .fetcher import Fetcher, FetchError, Page, url_key
from .grounding import check_fact, normalise
from .llm import LLM, ToolCallError
from .models import FIELDS, Company, Fact, PageSnapshot, Run, utcnow

FIELD_HELP = {
    "website": "the company's own website URL",
    "what_they_do": "what the company does, in one sentence",
    "target_customers": "who they sell to",
    "founder": "one fact per person, formatted 'Name - role'",
    "founded_year": "year the company was founded, only if a page states it",
    "headquarters": "city of headquarters",
    "product": "one named product or service per fact",
    "open_role": "one currently listed job opening per fact",
    "news": "one news item per fact: headline and date as shown",
}

SYSTEM_PROMPT = f"""You build a factual profile of one startup from public web pages.

Rules you must follow:
- Only record facts that a fetched page states explicitly. Never infer, estimate or use your own knowledge.
- For every fact, `quote` must be copied character for character from the page text you were given
  (a full sentence or phrase of at least 4 words). Code checks this; facts with quotes that are not
  on the page are rejected automatically.
- `value` should be a short, plain restatement of what the quote says. Do not add anything the quote does not say.
- If a field is not stated on any page you fetched, do not record it. List it in finish(not_found=...).
- No opinions, scores, judgments or predictions about the company.
- You can fetch at most {config.MAX_PAGES_PER_RUN} pages per run in total, including the profile page you start with.
  Only domains linked from the ajvc profile page are allowed. Social media sites are never fetched.
- Record the facts from a page as soon as you have read it. The ajvc profile page stays in this
  conversation for the whole run, but to save tokens the text and links of other pages may be
  removed once you fetch another page.
- Every reply must be a tool call. Call finish() when you are done.

Fields:
""" + "\n".join(f"- {k}: {v}" for k, v in FIELD_HELP.items())

TOOLS = [
    {
        "name": "fetch_page",
        "description": "Fetch a public web page and return its readable text and links.",
        "input_schema": {
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "required": ["url"],
        },
    },
    {
        "name": "record_fact",
        "description": "Record one fact. It is checked against the stored page text before it is kept.",
        "input_schema": {
            "type": "object",
            "properties": {
                "field": {"type": "string", "enum": FIELDS},
                "value": {"type": "string", "description": "Short plain value supported by the quote."},
                "source_url": {"type": "string", "description": "URL of a page fetched in this run."},
                "quote": {"type": "string", "description": "Exact text copied from that page."},
            },
            "required": ["field", "value", "source_url", "quote"],
        },
    },
    {
        "name": "finish",
        "description": "End the run. List the fields you could not find on any fetched page.",
        "input_schema": {
            "type": "object",
            "properties": {"not_found": {"type": "array", "items": {"type": "string", "enum": FIELDS}}},
            "required": ["not_found"],
        },
    },
]


class AgentRun:
    def __init__(self, db: Session, run: Run, llm: LLM, fetcher: Fetcher):
        self.db, self.run, self.llm, self.fetcher = db, run, llm, fetcher
        self.company: Company = run.company
        self.pages: dict[str, str] = {}        # url -> full text (for grounding)
        self.page_links: dict[str, list[str]] = {}  # url -> links on that page
        self.snapshot_ids: dict[str, int] = {}  # url -> PageSnapshot.id
        # url_key(any URL known to lead to a stored page) -> the URL that page is stored under.
        self.url_aliases: dict[str, str] = {}
        self.finished = False
        # Where page text sits in the conversation: (message index, block index, key holding the JSON).
        self.page_slots: list[tuple[int, int, str]] = []

    # ---------- helpers ----------
    def _store_page(self, page: Page) -> PageSnapshot:
        snap = PageSnapshot(
            run_id=self.run.id, url=page.url, http_status=page.status, text=page.text,
            text_sha256=hashlib.sha256(page.text.encode()).hexdigest(),
        )
        self.db.add(snap)
        self.db.flush()
        self.pages[page.url] = page.text
        self.page_links[page.url] = page.links
        self.snapshot_ids[page.url] = snap.id
        for u in (page.url, page.final_url):
            if u:
                self.url_aliases.setdefault(url_key(u), page.url)
        self.run.pages_fetched += 1
        audit.log(self.db, "agent", "fetch_page", "page_snapshot", snap.id,
                  run_id=self.run.id, url=page.url, chars=len(page.text))
        return snap

    def _page_for_model(self, page: Page) -> dict:
        text = page.text[: config.PAGE_TEXT_FOR_MODEL]
        return {
            "url": page.url,
            "text": text,
            "truncated": len(page.text) > len(text),
            "links": page.links[:80],
            "pages_left": config.MAX_PAGES_PER_RUN - self.run.pages_fetched,
        }

    # ---------- tools ----------
    def _stored_url(self, url: str) -> str | None:
        """The URL a page is stored under, if `url` is known to lead to an already-fetched page."""
        return self.url_aliases.get(url_key(url))

    def _same_page_again(self, stored_url: str, requested_url: str) -> dict:
        """A page fetched earlier in this run, shown again from the stored copy. Not a new fetch,
        so it does not count against the page limit."""
        if stored_url == self.company.ajvc_profile_url:
            return {"error": "That is the ajvc profile page, which is already in this conversation above."}
        payload = self._page_for_model(Page(url=stored_url, status=200, text=self.pages[stored_url],
                                            links=self.page_links[stored_url]))
        payload["note"] = (f"Already fetched in this run as {stored_url}; this is the stored copy and it does "
                           "not count against the page limit. Use that URL as source_url.")
        if requested_url != stored_url:
            payload["requested_url"] = requested_url
        return payload

    def tool_fetch_page(self, url: str) -> dict:
        stored = self._stored_url(url)
        if stored:
            return self._same_page_again(stored, url)
        if self.run.pages_fetched >= config.MAX_PAGES_PER_RUN:
            return {"error": "Page limit reached. Record facts from pages you have, then call finish()."}
        try:
            page = self.fetcher.fetch(url)
        except FetchError as e:
            audit.log(self.db, "agent", "fetch_refused", "run", self.run.id, url=url, reason=str(e))
            return {"error": str(e)}
        # The same page under another address: a redirect to a URL already fetched, or identical text
        # (e.g. with and without "www."). Not stored or counted again.
        same = self._stored_url(page.final_url) if page.final_url else None
        if not same and page.text.strip():  # empty pages (e.g. script-only sites) are not compared
            same = next((u for u, t in self.pages.items() if t == page.text), None)
        if same:
            self.url_aliases.setdefault(url_key(url), same)
            audit.log(self.db, "agent", "fetch_duplicate", "run", self.run.id, url=url, same_as=same)
            return self._same_page_again(same, url)
        self._store_page(page)
        return self._page_for_model(page)

    def tool_record_fact(self, field: str, value: str, source_url: str, quote: str) -> dict:
        value, quote = (value or "").strip(), (quote or "").strip()
        if field not in FIELDS:
            return {"accepted": False, "reason": f"Unknown field. Use one of {FIELDS}."}
        if not value or len(value) > 300 or len(quote) > 600:
            return {"accepted": False, "reason": "value must be 1-300 chars and quote at most 600 chars."}

        existing = self.db.scalars(select(Fact).where(
            Fact.company_id == self.company.id, Fact.field == field,
            Fact.status.in_(["pending", "approved"]),
        )).all()
        if any(normalise(f.value) == normalise(value) for f in existing):
            return {"accepted": False, "reason": "Duplicate of an existing fact."}

        # The model may write the source URL differently from how the page was stored
        # (e.g. without the trailing "/"). Use the stored URL, so the check and the saved fact
        # point at the real snapshot. Unknown URLs are left as they are and fail the check.
        source_url = self._stored_url(source_url or "") or source_url
        result = check_fact(value, quote, source_url, self.pages)
        fact = Fact(
            company_id=self.company.id, run_id=self.run.id, field=field, value=value,
            source_url=source_url, quote=quote, snapshot_id=self.snapshot_ids.get(source_url),
            status="pending" if result.passed else "auto_rejected",
            check_notes=result.warnings if result.passed else result.reasons,
        )
        self.db.add(fact)
        self.db.flush()
        audit.log(self.db, "agent", "record_fact", "fact", fact.id, run_id=self.run.id,
                  field=field, status=fact.status, notes=fact.check_notes)
        if result.passed:
            return {"accepted": True, "status": "pending human review", "warnings": result.warnings}
        return {"accepted": False, "status": "auto_rejected", "reasons": result.reasons}

    def tool_finish(self, not_found: list[str]) -> dict:
        self.run.not_found = sorted({f for f in not_found if f in FIELDS})
        self.finished = True
        return {"ok": True}

    def _compacted(self, messages: list[dict]) -> list[dict]:
        """Copy of the conversation where, apart from the ajvc profile page, only the newest
        KEEP_FULL_PAGES pages keep their text and links.
        The profile page (always the first slot) is never trimmed: it lists the company's website and
        news links, and the allowed domains come from it. Without it the model loses those links and
        guesses URLs.
        The stored snapshots are untouched, so the quote check still uses full pages."""
        others = self.page_slots[1:]
        old = others[: max(0, len(others) - config.KEEP_FULL_PAGES)]
        out = copy.deepcopy(messages)
        for mi, bi, key in old:
            block = out[mi]["content"][bi]
            payload = json.loads(block[key])
            payload["text"] = ("[Removed from the conversation to save tokens. Facts from this page should "
                               "already be recorded. The full page is still stored for the quote check.]")
            payload["links"] = []
            block[key] = json.dumps(payload, ensure_ascii=False)
        if others:
            self._fit_request_limit(out, others[-1])
        return out

    @staticmethod
    def _request_chars(messages: list[dict]) -> int:
        """Characters the model is sent: system prompt, tool definitions and message contents."""
        n = len(SYSTEM_PROMPT) + len(json.dumps(TOOLS, ensure_ascii=False))
        for m in messages:
            for b in m["content"]:
                if b["type"] == "text":
                    n += len(b["text"])
                elif b["type"] == "tool_result":
                    n += len(b["content"])
                elif b["type"] == "tool_use":
                    n += len(b["name"]) + len(json.dumps(b.get("input") or {}, ensure_ascii=False))
        return n

    def _fit_request_limit(self, out: list[dict], newest_slot: tuple[int, int, str]) -> None:
        """If the request would exceed MAX_REQUEST_TOKENS (estimated), shorten the newest page's text
        and links in proportion, and say so in the page itself. The ajvc profile page is never shortened."""
        if not config.MAX_REQUEST_TOKENS:
            return
        over = self._request_chars(out) - int(config.MAX_REQUEST_TOKENS * config.CHARS_PER_TOKEN)
        if over <= 0:
            return
        mi, bi, key = newest_slot
        block = out[mi]["content"][bi]
        payload = json.loads(block[key])
        text, links = payload["text"], payload["links"]
        size = len(text) + len(json.dumps(links, ensure_ascii=False))
        keep = max(0.0, (size - over - 200) / size) if size else 0.0  # 200: room for the note below
        payload["text"] = text[: int(len(text) * keep)]
        payload["links"] = links[: int(len(links) * keep)]
        payload["truncated"] = True
        payload["note"] = "Shortened to fit the request size limit; the rest of this page is not shown."
        block[key] = json.dumps(payload, ensure_ascii=False)

    @staticmethod
    def _add_user_text(messages: list[dict], text: str) -> None:
        """Add a note for the model. Appended to the last user message if there is one, so roles
        keep alternating; appending at the end never moves the page slots recorded earlier."""
        block = {"type": "text", "text": text}
        if messages and messages[-1]["role"] == "user":
            messages[-1]["content"].append(block)
        else:
            messages.append({"role": "user", "content": [block]})

    def _dispatch(self, name: str, args: dict) -> dict:
        try:
            if name == "fetch_page":
                return self.tool_fetch_page(args["url"])
            if name == "record_fact":
                return self.tool_record_fact(args["field"], args["value"], args["source_url"], args["quote"])
            if name == "finish":
                return self.tool_finish(args.get("not_found", []))
            return {"error": f"Unknown tool {name}"}
        except KeyError as e:
            return {"error": f"Missing argument {e}"}

    # ---------- main loop ----------
    def execute(self) -> None:
        # Step 1 is done by code so every run starts from the same trusted page.
        profile = self.fetcher.fetch(self.company.ajvc_profile_url)
        self._store_page(profile)
        allowed = self.fetcher.allow_links_from_profile(profile.links)
        audit.log(self.db, "system", "allowed_domains", "run", self.run.id, added=allowed)
        self.db.commit()

        first = self._page_for_model(profile)
        messages: list[dict] = [{
            "role": "user",
            "content": [
                {"type": "text", "text": f"Company: {self.company.name}\nIts ajvc profile page has been fetched for you:"},
                {"type": "text", "text": json.dumps(first, ensure_ascii=False)},
                {"type": "text", "text": (
                    f"Allowed domains for further fetches: {sorted(self.fetcher.allowed_domains)}\n"
                    "Record every fact you can support with an exact quote, then call finish()."
                )},
            ],
        }]
        self.page_slots.append((0, 1, "text"))

        bad_turns = 0  # consecutive turns that produced no usable tool call
        for turn in range(config.MAX_AGENT_TURNS):
            # Every turn must be a tool call. On the last allowed turn the model must call finish(),
            # so a run that reaches the turn limit still ends with its not_found list.
            last_turn = turn == config.MAX_AGENT_TURNS - 1
            if last_turn:
                self._add_user_text(messages, "This is your last turn. Call finish() now.")
            try:
                resp = self.llm.complete(SYSTEM_PROMPT, self._compacted(messages), TOOLS,
                                         tool_choice="finish" if last_turn else "any")
            except ToolCallError as e:
                bad_turns += 1
                audit.log(self.db, "agent", "invalid_tool_call", "run", self.run.id, reason=e.detail)
                self.db.commit()
                if bad_turns >= config.MAX_BAD_TOOL_TURNS:
                    break
                self._add_user_text(messages, (
                    f"Your last tool call was rejected and not run: {e.detail}\n"
                    "Call the tool again with arguments that match its schema exactly."))
                continue

            tool_uses = [b for b in resp.content if b["type"] == "tool_use"]
            if not tool_uses:
                # Only possible if a provider ignores tool_choice; tell the model and let it continue.
                bad_turns += 1
                audit.log(self.db, "agent", "no_tool_call", "run", self.run.id)
                self.db.commit()
                if bad_turns >= config.MAX_BAD_TOOL_TURNS:
                    break
                if resp.content:
                    messages.append({"role": "assistant", "content": resp.content})
                self._add_user_text(messages, (
                    "Reply with a tool call: fetch_page, record_fact, or finish() if you are done."))
                continue

            bad_turns = 0
            messages.append({"role": "assistant", "content": resp.content})
            results = []
            for tu in tool_uses:
                out = self._dispatch(tu["name"], tu.get("input") or {})
                if tu["name"] == "fetch_page" and "text" in out:
                    self.page_slots.append((len(messages), len(results), "content"))
                results.append({"type": "tool_result", "tool_use_id": tu["id"],
                                "content": json.dumps(out, ensure_ascii=False)})
            messages.append({"role": "user", "content": results})
            self.db.commit()
            if self.finished:
                break


def run_agent(db: Session, run_id: int, llm: LLM, fetcher: Fetcher) -> Run:
    run = db.get(Run, run_id)
    run.status, run.started_at, run.model = "running", utcnow(), getattr(llm, "model", "")
    audit.log(db, "system", "run_started", "run", run.id, company=run.company.slug, model=run.model)
    db.commit()
    agent = AgentRun(db, run, llm, fetcher)
    try:
        agent.execute()
        run.status = "done" if agent.finished else "incomplete"
        if not agent.finished:
            run.error = ("Agent stopped without calling finish(): the model gave no usable tool call "
                         f"{config.MAX_BAD_TOOL_TURNS} turns in a row, or not on its last turn. "
                         "See invalid_tool_call / no_tool_call in the audit log.")
    except Exception as e:  # keep the run record honest instead of crashing the worker
        db.rollback()
        run = db.get(Run, run_id)
        run.status, run.error = "failed", f"{e.__class__.__name__}: {e}"
    run.finished_at = utcnow()
    audit.log(db, "system", "run_finished", "run", run.id, status=run.status,
              pages_fetched=run.pages_fetched, not_found=run.not_found, error=run.error)
    db.commit()
    return run
