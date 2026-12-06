# ajvc Portfolio Fact Book

An agent that builds a **cited, human-reviewed fact sheet** for each company in [ajvc's public portfolio](https://www.ajuniorvc.com/portfolio).

The model proposes facts. Code checks that each fact's quote appears **word for word** on a page the agent actually fetched. A person approves or rejects what's left. Only approved facts are shown or used to answer questions.

Built by Tanya as a working sample for ajvc's Full Stack AI Engineer role.

## Ground rules

1. Every fact has a source URL and an exact quote from that page.
2. The quote is checked by code, not by the model. If it isn't on the stored page, the fact is auto-rejected.
3. If the agent can't find something, it says "not found". Empty beats wrong.
4. No judgments: no scores, no "needs help" flags, no predictions.
5. A human approves before anything is final, and every action is in an audit log.
6. Public pages only. No logins, no LinkedIn.

## How it works

```
ajvc profile page ──(code fetches)──► agent (LLM via Groq, tool calling)
                                       │  fetch_page  → only domains linked from the profile, robots.txt respected, max 6 pages
                                       │  record_fact → quote checked against the stored page text
                                       │  finish      → lists fields it couldn't find
                                       ▼
                        facts: auto_rejected │ pending ──► human review ──► approved
                                                                              │
                                              "Ask the fact book" (approved facts only, citations checked in code)
```

See [ARCHITECTURE.md](ARCHITECTURE.md) for the full design.

**Stack:** Python, FastAPI, Uvicorn, SQLAlchemy, PostgreSQL · Next.js + TypeScript · LLM tool calling via Groq (default model `llama-3.3-70b-versatile`; Anthropic Claude also supported) · Docker Compose · pytest

## Run it

You need a Groq API key: create one at console.groq.com/keys. To use Claude instead, set `LLM_PROVIDER=anthropic` and `ANTHROPIC_API_KEY`.

### Option A: Docker (Postgres + backend + dashboard)

> Not yet tested: the Docker files were written in an environment where Docker couldn't run. Option B has been tested.

```bash
cp .env.example .env        # then put your key in .env
docker compose up --build
```

Dashboard: http://localhost:3000 · API: http://localhost:8000/docs

### Option B: without Docker (SQLite)

```bash
# backend
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
# put GROQ_API_KEY=gsk_... in a .env file in the project root (copy .env.example); it is read automatically
uvicorn app.main:app --reload --port 8000

# dashboard (new terminal)
cd frontend
npm install
npm run dev
```

### Run the agent

From the dashboard, click **Run agent** on a company. Or from the command line:

```bash
cd backend
python -m app.cli run dialflo      # one company
python -m app.cli run --first 5    # first 5, alphabetically
```

Then open **Review queue**, approve or reject facts, and try **Ask**.

### Tests

```bash
cd backend && pytest
```

The tests use a fake model and a saved copy of one real ajvc profile page. They check the code (quote check, fetch limits, review flow, citation checks), **not** the model's accuracy.

## Evaluation

The eval compares the agent's facts with facts collected by hand from the companies' own pages. See [eval/README.md](eval/README.md).

**Results: not run yet.** Numbers will go here once ~30 facts across 5 companies have been labelled by hand.

<!-- After running eval/run_eval.py, replace the line above with:
| Metric | Value |
|---|---|
| Precision (approved facts) | X% (a/b) |
| Coverage | X% (a/b) |
| Quote-check rejections | a/b |
Based on N labels across M companies, labelled on <date>. Model: <LLM_MODEL>.
-->

## Known limits

- **Public data only.** Pre-seed companies publish little, so many fields will be "not found". In production this would plug into founder updates and portfolio metrics.
- **JavaScript-only websites** return little text, so the agent finds less on those sites. This is recorded, not worked around.
- **The quote check proves the words are on the page, not that the value reads them correctly.** That's why a person reviews every fact, and why the reviewer sees a warning when the value has words the quote doesn't.
- **The portfolio list** is a copy of the ajvc page from 5 Dec 2026 (25 companies). Re-check it before relying on it.
- **Groq rate limits.** Groq's base plan has low tokens-per-minute limits on some models (8K TPM listed for several on 5 Dec 2026). To fit, the model sees at most 6,000 characters per page, only the ajvc profile page and the newest page stay in the conversation, no request is larger than `MAX_REQUEST_TOKENS` (default 6,000; Groq rejects larger ones with HTTP 413), and the client waits and retries when Groq returns 429. Runs can be slow because of this. Check your own limits at console.groq.com/settings/limits.
- **Runs use FastAPI background tasks.** In production they would go on a job queue (SQS/Celery) with retries, and there would be logins for reviewers.
- **No database migrations yet.** Tables are created on startup.
