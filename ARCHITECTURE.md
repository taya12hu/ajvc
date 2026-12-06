# ajvc Portfolio Fact Book — Architecture

## 1. What this is

A small system that builds a **cited, human-reviewed fact sheet** for each company in ajvc's public portfolio.

An AI agent reads public pages about a company and proposes facts. A fact is only kept if the exact sentence it is based on can be found, word for word, in a page the agent actually fetched. A person then approves or rejects each fact. Only approved facts appear in the fact book and in answers.

## 2. Ground rules (the "no making things up" rules)

1. **Every fact has a source URL and an exact quote** from that page.
2. **The quote is checked by code, not by the model.** If the quote is not in the stored copy of the page, the fact is auto-rejected and never shown as a fact.
3. **If the agent cannot find something, it says "not found".** Empty is better than wrong.
4. **No judgments.** No scores, no "needs help", no predictions, no rankings. Only what the company or ajvc has said publicly.
5. **A human approves before anything is final.** Every action (agent or human) is written to an audit log.
6. **Public pages only.** No logins, no LinkedIn scraping, no private data.

## 3. What we know vs. what we don't (checked on 5 Dec 2026)

**Known (seen directly):**
- `ajuniorvc.com/portfolio` lists 25 companies (an earlier count of 24 in chat was a miscount). For each it shows name, city, cohort (e.g. `25C1`), a one-line description, tags, and a link to a profile page at `ajuniorvc.com/portfolio-companies/<slug>`.
- The Dialflo profile page contains: a link to the company website, a LinkedIn link, a "Company Overview" paragraph, a "Founding Team" section, and an "In the News" section with links.
- The pages are built with Framer and the text is present in the HTML (no JavaScript needed to read it).

**Not known yet (must be handled, not assumed):**
- Whether **every** profile page has all of those sections. Only Dialflo was checked. The agent must handle missing sections.
- Whether each company's own website returns readable text. Some sites need JavaScript; for those the fetch will return little text and facts will be "not found". We will record this, not work around it.
- How well the model performs. **No accuracy numbers exist until the eval is run on real data** (section 8).

**Environment constraint:**
- The workspace where this code was written **cannot reach** ajuniorvc.com or company sites (blocked by its network allowlist). Live runs happen on Tanya's machine. Automated tests use a saved copy of the real Dialflo profile page and a fake model, so they test the code, not the model.

## 4. Components

```
                 ┌──────────────────────────────┐
                 │  Next.js dashboard (TS)      │
                 │  - Portfolio grid            │
                 │  - Company fact sheet        │
                 │  - Review queue              │
                 │  - Ask the fact book         │
                 │  - Audit log                 │
                 └──────────────┬───────────────┘
                                │ REST (JSON)
                 ┌──────────────▼───────────────┐
                 │  FastAPI backend (Uvicorn)   │
                 │  /companies /facts /runs     │
                 │  /review /ask /audit         │
                 └───┬──────────────┬───────────┘
                     │              │
          ┌──────────▼───┐   ┌──────▼─────────────────────┐
          │ PostgreSQL   │   │ Agent runner (background)  │
          │ (SQLite for  │   │  - LLM (Groq), tool calling│
          │  local dev)  │   │  - fetch_page tool         │
          └──────────────┘   │  - record_fact tool        │
                             │  - grounding check (code)  │
                             └──────┬─────────────────────┘
                                    │ HTTP GET (robots.txt respected)
                             ┌──────▼─────────────────────┐
                             │ Public pages: ajvc profile │
                             │ page, company site, news   │
                             │ links from the profile     │
                             └────────────────────────────┘
```

## 5. Data model

| Table | Purpose | Key columns |
|---|---|---|
| `companies` | Seeded from the ajvc portfolio page | slug, name, city, cohort, one_liner, tags, ajvc_profile_url |
| `runs` | One agent run for one company | id, company_id, status (queued/running/done/failed), started_at, finished_at, model, pages_fetched, not_found (fields the agent reported missing), error |
| `page_snapshots` | Exact text of every page the agent fetched | id, run_id, url, fetched_at, http_status, text, text_sha256 |
| `facts` | Every fact the agent proposed | id, company_id, run_id, field, value, source_url, quote, snapshot_id, status, check_notes, reviewed_at |
| `audit_log` | Every action, by agent or human | id, at, actor (agent/human/system), action, entity, entity_id, details (JSON) |

**Fact `status` values:**
- `auto_rejected`: quote not found in the page snapshot (or source not fetched in this run). Never shown as a fact; kept for audit.
- `pending`: passed the grounding check, waiting for a human.
- `approved` / `rejected`: decided by a human.

## 6. Agent design

**Start pages for a company:** its ajvc profile page only. Any other page must be reached through a link found on an already-fetched page.

**Allowed domains per run:** `ajuniorvc.com`, plus every external domain linked from the company's ajvc profile page (in practice: the company website and linked news articles), minus a fixed denylist of social and newsletter domains (LinkedIn, X/Twitter, Instagram, YouTube, Reddit, Facebook, Mailchimp links, Framer image CDN). The footer of every ajvc page links to ajvc's own social accounts, which is why the denylist is needed. Max 6 page fetches per run.

**The same page is never fetched or counted twice (6 Dec):** a URL is recognised as already fetched if it is equivalent to one (RFC 3986: case of scheme/host, default port, empty path = "/", no #fragment), if it redirects to one, or if its text is identical to one (this catches `www.` vs no `www.` without assuming they are always the same site). The model then gets the stored copy, which does not count against the page limit. A fact's `source_url` written in an equivalent form is matched to the stored page.

**Tools the model can call:**
- `fetch_page(url)` → readable text (scripts/styles removed, trimmed) + list of links. Refuses URLs outside the allowed domains or disallowed by robots.txt.
- `record_fact(field, value, source_url, quote)` → runs the grounding check immediately and tells the model if the fact was accepted for review or auto-rejected, and why.
- `finish(not_found: [fields])` → ends the run and lists fields the agent could not find.

**Fields (fixed list):**
`website`, `what_they_do`, `target_customers`, `founder` (one fact per person, "Name — role"), `founded_year`, `headquarters`, `product`, `open_role`, `news`.

**Grounding check (deterministic code):**
1. `source_url` must be a page fetched in this run.
2. `quote` must be at least 4 words.
3. After normalising (lowercase, collapse whitespace, unify quotes and dashes), `quote` must appear in that page's stored text.
4. Soft check: important words/numbers in `value` should appear in `quote`. If not, the fact still goes to review but is marked `value not found in quote` for the reviewer.

**Token budget (added when switching to Groq, 5 Dec):**
Groq's docs list 8K tokens per minute for several models on the base plan, and the agent resends the whole conversation on every step. So with Groq:
- the model sees at most 6,000 characters of each page (`PAGE_TEXT_FOR_MODEL`); the full text is still stored and used for the quote check
- the ajvc profile page (text and links) stays in the conversation for the whole run. Apart from it, only the newest page's text and links stay (`KEEP_FULL_PAGES=1`); older pages are replaced with a short note, and the prompt tells the model to record a page's facts before fetching the next one. (Changed 6 Dec: before this the profile page was trimmed too, so the model lost the news links and guessed URLs that returned 404.)
- no request is larger than `MAX_REQUEST_TOKENS` (default 6,000 with Groq; estimated as characters / `CHARS_PER_TOKEN`). If it would be, the newest page's text and links are shortened for the model and marked as shortened; the profile page never is. Groq rejects any single request above the model's per-minute input limit with HTTP 413 (7,000 for `qwen/qwen3.8-27b` on 6 Dec).
- on HTTP 429 the client waits for Groq's `retry-after` and retries (up to 5 times)
- `messages[].name` is never sent (Groq's docs say it causes a 400 error)

**How a run ends (6 Dec):**
- every turn must be a tool call (`tool_choice: "required"` on Groq, `{"type": "any"}` on Anthropic); on the last allowed turn (`MAX_AGENT_TURNS`) the model is forced to call `finish()`, so a run that uses all its turns still reports its `not_found` list
- when Groq rejects a malformed tool call (HTTP 400, `tool_use_failed`), the agent logs `invalid_tool_call` and tells the model what was wrong so it can call the tool again. Sending the identical request again did not help in a live run
- after `MAX_BAD_TOOL_TURNS` (default 3) turns in a row without a usable tool call, the run stops as `incomplete`; facts recorded before that are kept for review

## 7. Review, ask and audit

- **Review queue:** shows each pending fact with its quote and a link to the source. Approve or reject; both are logged.
- **Ask the fact book:** the question and the **approved facts only** are sent to the model. The answer must cite fact IDs. Code removes any cited ID that does not exist. If no approved fact supports an answer, it replies "Not in the fact book."
- **Audit log:** every run, fetch, fact, check result and review decision.

## 8. Evaluation (honest version)

- `eval/labels.csv`: Tanya fills this **by hand** by reading company pages herself: company, field, correct value, source URL.
- `eval/run_eval.py` compares the agent's facts with the labels and reports:
  - **Precision:** of the facts the agent proposed for labelled fields, how many match a label.
  - **Coverage:** of the labelled facts, how many the agent found.
  - **Grounding rejections:** how many proposed facts failed the quote check.
- Matching is done by normalised text overlap, and every mismatch is printed so a human can check it. The report must state how many labels it is based on.
- **The README shows no numbers until this has been run on real data.**

## 9. Deliberately left out

- Scoring, "needs help" flags, predictions (see rule 4).
- Web search (no search API is part of this; only pages linked from the ajvc profile are used).
- Login-protected pages and LinkedIn.
- A job queue (Celery/SQS). Runs use FastAPI background tasks. The README says how this would change in production.

## 10. Stack

- Backend: Python 3.11+, FastAPI, Uvicorn, SQLAlchemy 2, httpx, BeautifulSoup
- Model: **Groq** (OpenAI-compatible Chat Completions API, called with httpx) by default, model `llama-3.3-70b-versatile`. Anthropic Claude is kept as an option (`LLM_PROVIDER=anthropic`). Model set by `LLM_MODEL`; needs Tanya's own `GROQ_API_KEY`.
- Database: PostgreSQL (Docker), SQLite allowed for quick local runs
- Frontend: Next.js (App Router), TypeScript
- Tests: pytest with a fake model and a saved real page
- Docker Compose for Postgres + backend + frontend

## 11. Open questions

- Which Groq model gives the best accuracy within the rate limits? Unknown until the eval is run. `openai/gpt-oss-120b` is a reasonable second model to compare.
- How many of the 25 company websites are readable without JavaScript? Unknown until a live run.
