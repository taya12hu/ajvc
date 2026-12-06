# ajvc Portfolio Fact Book

An AI research agent that builds a **verified fact sheet for every company in [ajvc's public portfolio](https://www.ajuniorvc.com/portfolio)**, where every fact is backed by an exact quote from its source and approved by a person before it is used.

## What problem it solves

Language models are good at reading web pages and pulling out facts, but they also make things up. For an investment team, a wrong fact in a portfolio profile is worse than a missing one.

The fact book is designed so that nothing the AI says is trusted on its own:

- The agent must attach the **exact sentence** each fact came from.
- **Code, not the model,** checks that this sentence really appears on a page the agent fetched. If it doesn't, the fact is rejected automatically.
- A **person reviews** every fact that passes, and only approved facts appear on company profiles or in answers.
- **Everything is recorded** in an audit log: every page read, every fact proposed, every check result and every review decision.

## How it works

```
 1. Portfolio list        25 companies seeded from ajuniorvc.com/portfolio
          │
 2. AI research           The agent reads the company's ajvc profile page, its website
          │               and the news articles linked from the profile (max 6 pages)
          │
 3. Fact proposals        For each fact: field, value, source URL and the exact quote
          │
 4. Quote check (code)    Quote not found word for word on the stored page? → auto-rejected
          │
 5. Human review          Review queue: a person approves or rejects each remaining fact
          │
 6. Verified profile      Approved facts appear on the company's profile page
          │
 7. Ask                   Questions are answered from approved facts only, with citations
```

A completed run also lists the fields the agent **could not find**, shown on the company's profile. "Not found" is a valid answer: an empty field is better than a wrong one.

### What the agent looks for

| Field | Meaning |
|---|---|
| Website | The company's own website |
| What they do | What the company does, in one sentence |
| Target customers | Who they sell to |
| Founders | One fact per person, as "Name - role" |
| Founded | Year founded, only if a page states it |
| Headquarters | City of headquarters |
| Products | One named product or service per fact |
| Open roles | One current job opening per fact |
| News | One news item per fact: headline and date as shown |

### Ground rules

1. Every fact has a source URL and an exact quote from that page.
2. The quote is checked by code, not by the model.
3. If the agent can't find something, it says "not found".
4. No judgments: no scores, no "needs help" flags, no predictions.
5. A person approves before anything is final, and every action is in the audit log.
6. Public pages only: no logins, no LinkedIn, no private data.

## The dashboard

| Page | What it is for |
|---|---|
| **Portfolio** | All companies with cohort, city, tags and fact counts. Start an agent run from here. |
| **Company profile** | The company's approved facts with their quotes and sources, the fields that were not found, and the run history. |
| **Review queue** | Approve or reject the facts the agent found. Shows progress, filters by company, category, status and quote-check result, and every fact's source and saved page copy. |
| **Ask** | Ask a question about the portfolio. Answers use approved facts only and cite them. |
| **Audit log** | Every run, page fetch, fact and review decision. |

Every quote links to a **saved copy of the page** with the quote highlighted, so a reviewer can see exactly what the check used, even if the live page has changed since.

## Tech stack

- **Backend:** Python, FastAPI, SQLAlchemy, httpx, BeautifulSoup
- **AI:** tool-calling agent on [Groq](https://console.groq.com) (OpenAI-compatible API); Anthropic Claude also supported
- **Database:** PostgreSQL (Docker) or SQLite (local, no setup)
- **Frontend:** Next.js (App Router) + TypeScript
- **Tests:** pytest, with a fake model and a saved copy of a real profile page
- **Packaging:** Docker Compose

See [ARCHITECTURE.md](ARCHITECTURE.md) for the components, data model and agent design.

## Project structure

```
backend/
  app/
    agent.py        the fact-finding agent loop and its tools
    grounding.py    the quote check
    fetcher.py      page fetching: allowed domains, robots.txt, text extraction
    llm.py          Groq and Anthropic clients
    main.py         REST API
    ask.py          question answering over approved facts
    models.py       database tables
    seed.py         loads the portfolio list
    cli.py          run the agent from the command line
  seed/portfolio.json   the 25 companies, copied from ajuniorvc.com/portfolio
  tests/
frontend/
  app/              dashboard pages (portfolio, company, review, ask, audit)
  lib/api.ts        typed API client
eval/               evaluation against hand-labelled facts
```

## Getting started

### Prerequisites

- Python 3.11+
- Node.js 20.9+
- A Groq API key from [console.groq.com/keys](https://console.groq.com/keys)

### 1. Configure

Copy `.env.example` to `.env` in the project root and add your key:

```
GROQ_API_KEY=gsk_...
LLM_MODEL=qwen/qwen3.8-27b
```

`LLM_MODEL` is optional (default `llama-3.3-70b-versatile`), but not every Groq key has access to every model. If a run fails with `model_not_found`, list the models your key can use with `GET https://api.groq.com/openai/v1/models` and choose one that supports tool use.

### 2. Run locally (SQLite)

```bash
# backend
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

# dashboard (in a second terminal)
cd frontend
npm install
npm run dev
```

Open http://localhost:3000. The API docs are at http://localhost:8000/docs.

### Or run with Docker (PostgreSQL)

```bash
docker compose up --build
```

> The Docker setup has not been tested yet. The local setup above has.

### 3. Research a company

Open a company in the dashboard and click **Run agent**, or use the command line:

```bash
cd backend
python -m app.cli run dialflo      # one company
python -m app.cli run --first 5    # first 5, alphabetically
```

A run takes a few minutes on Groq's free plan. Then open **Review queue** to approve or reject what it found, and try **Ask**.

### Run the tests

```bash
cd backend
pytest
```

The tests use a fake model and a saved copy of one real ajvc profile page, so they need no API key or network. They check the code (quote check, fetch limits, agent loop, review flow, citation checks), not the model's accuracy.

## Configuration

All settings are environment variables, read from `.env` in the project root. Real environment variables take precedence.

| Variable | Default | What it does |
|---|---|---|
| `LLM_PROVIDER` | `groq` | `groq` or `anthropic` |
| `GROQ_API_KEY` | — | Required for Groq |
| `ANTHROPIC_API_KEY` | — | Required for Anthropic |
| `LLM_MODEL` | `llama-3.3-70b-versatile` (Groq), `claude-sonnet-5-5` (Anthropic) | Model to use |
| `DATABASE_URL` | `sqlite:///./factbook.db` | Database connection |
| `MAX_PAGES_PER_RUN` | `6` | Pages the agent may fetch per company, including the profile page |
| `MAX_AGENT_TURNS` | `20` | Model turns per run; the last turn must call `finish()` |
| `MAX_BAD_TOOL_TURNS` | `3` | A run stops after this many turns in a row without a usable tool call |
| `PAGE_TEXT_FOR_MODEL` | `6000` (Groq), `12000` (Anthropic) | Characters of each page the model sees; the full page is always stored for the quote check |
| `KEEP_FULL_PAGES` | `1` (Groq), `99` (Anthropic) | Pages kept in full in the conversation, besides the ajvc profile page |
| `MAX_REQUEST_TOKENS` | `6000` (Groq), off (Anthropic) | Largest request sent to the model; keep it under your model's per-minute input limit |
| `LLM_MAX_RETRIES` | `5` | Retries when the provider returns HTTP 429 |
| `LLM_MAX_WAIT_SECONDS` | `60` | Longest wait between those retries |
| `CORS_ORIGINS` | `http://localhost:3000` | Dashboard origins allowed to call the API |

## Evaluation

The evaluation compares the agent's facts with facts collected by hand from the companies' own pages, and reports precision, coverage and quote-check rejections. See [eval/README.md](eval/README.md).

**Results: not run yet.** No accuracy numbers are published until about 30 facts across 5 companies have been labelled by hand.

## Known limitations

- **Public data only.** Early-stage companies publish little, so many fields will be "not found".
- **JavaScript-only websites** return little readable text, so the agent finds less on them.
- **The quote check proves the words are on the page, not that the fact reads them correctly.** That is why a person reviews every fact, and why the review queue warns when a fact uses words or numbers the quote doesn't contain.
- **The portfolio list is a fixed copy** of the ajvc page from 5 Dec 2026. It does not update on its own.
- **Groq's free plan is slow for this.** Its per-minute token limits mean most agent steps wait, so a run takes several minutes, and a run can fail if the limit is hit repeatedly. Check your limits at [console.groq.com/settings/limits](https://console.groq.com/settings/limits).
- **No undo for review decisions.** Once a fact is approved or rejected, the decision is final (and logged).
- **Runs use FastAPI background tasks** rather than a job queue, there are no user logins, and there are no database migrations (tables are created on startup).
