from collections import Counter
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import ask as ask_mod
from . import audit, config
from .agent import run_agent
from .db import SessionLocal, init_db
from .fetcher import Fetcher
from .llm import make_llm
from .models import FIELDS, AuditLog, Company, Fact, PageSnapshot, Run, utcnow
from .seed import seed


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    with SessionLocal() as db:
        seed(db)
    yield


app = FastAPI(title="ajvc Portfolio Fact Book", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])


# ---------- dependencies (overridden in tests) ----------
def get_session_factory():
    return SessionLocal


def get_db(factory=Depends(get_session_factory)):
    with factory() as db:
        yield db


def get_llm():
    try:
        return make_llm()
    except RuntimeError as e:
        raise HTTPException(503, str(e))


def get_fetcher_factory():
    return Fetcher


# ---------- serialisers ----------
def fact_out(f: Fact) -> dict:
    return {
        "id": f.id, "company_slug": f.company.slug, "company_name": f.company.name, "run_id": f.run_id,
        "field": f.field, "value": f.value, "source_url": f.source_url, "quote": f.quote,
        "snapshot_id": f.snapshot_id, "status": f.status, "check_notes": f.check_notes,
        "created_at": f.created_at, "reviewed_at": f.reviewed_at,
    }


def run_out(r: Run) -> dict:
    return {
        "id": r.id, "company_slug": r.company.slug, "status": r.status, "model": r.model,
        "started_at": r.started_at, "finished_at": r.finished_at, "pages_fetched": r.pages_fetched,
        "not_found": r.not_found, "error": r.error,
    }


def company_out(c: Company, counts: dict | None = None) -> dict:
    return {
        "slug": c.slug, "name": c.name, "city": c.city, "cohort": c.cohort, "one_liner": c.one_liner,
        "tags": c.tags, "ajvc_profile_url": c.ajvc_profile_url,
        "counts": counts or {}, "last_run": run_out(c.runs[0]) if c.runs else None,
    }


def get_company_or_404(db: Session, slug: str) -> Company:
    c = db.scalar(select(Company).where(Company.slug == slug))
    if not c:
        raise HTTPException(404, "Company not found")
    return c


# ---------- routes ----------
@app.get("/health")
def health():
    return {"ok": True}


@app.get("/fields")
def fields():
    return FIELDS


@app.get("/companies")
def list_companies(db: Session = Depends(get_db)):
    counts: dict[int, Counter] = {}
    for company_id, status, n in db.execute(
        select(Fact.company_id, Fact.status, func.count()).group_by(Fact.company_id, Fact.status)
    ):
        counts.setdefault(company_id, Counter())[status] = n
    companies = db.scalars(select(Company).order_by(Company.name)).all()
    return [company_out(c, dict(counts.get(c.id, {}))) for c in companies]


@app.get("/companies/{slug}")
def get_company(slug: str, db: Session = Depends(get_db)):
    c = get_company_or_404(db, slug)
    facts = db.scalars(select(Fact).where(Fact.company_id == c.id).order_by(Fact.field, Fact.id)).all()
    counts = Counter(f.status for f in facts)
    out = company_out(c, dict(counts))
    out["approved_facts"] = [fact_out(f) for f in facts if f.status == "approved"]
    out["runs"] = [run_out(r) for r in c.runs]
    return out


@app.post("/companies/{slug}/runs", status_code=202)
def start_run(slug: str, background: BackgroundTasks, db: Session = Depends(get_db),
              llm=Depends(get_llm), fetcher_factory=Depends(get_fetcher_factory),
              session_factory=Depends(get_session_factory)):
    c = get_company_or_404(db, slug)
    if any(r.status in ("queued", "running") for r in c.runs):
        raise HTTPException(409, "A run for this company is already in progress.")
    run = Run(company_id=c.id, status="queued")
    db.add(run)
    db.flush()
    audit.log(db, "human", "run_requested", "run", run.id, company=slug)
    db.commit()

    def job(run_id: int):
        with session_factory() as s:
            run_agent(s, run_id, llm, fetcher_factory())

    # Production note: this would go to a job queue (SQS/Celery). See README.
    background.add_task(job, run.id)
    db.refresh(run)
    return run_out(run)


@app.get("/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_db)):
    r = db.get(Run, run_id)
    if not r:
        raise HTTPException(404, "Run not found")
    out = run_out(r)
    out["facts"] = [fact_out(f) for f in db.scalars(select(Fact).where(Fact.run_id == r.id)).all()]
    out["pages"] = [{"id": s.id, "url": s.url, "fetched_at": s.fetched_at, "http_status": s.http_status}
                    for s in r.snapshots]
    return out


@app.get("/facts")
def list_facts(status: str | None = None, company: str | None = None, db: Session = Depends(get_db)):
    q = select(Fact).order_by(Fact.id)
    if status:
        q = q.where(Fact.status == status)
    if company:
        q = q.where(Fact.company_id == get_company_or_404(db, company).id)
    return [fact_out(f) for f in db.scalars(q).all()]


@app.get("/review")
def review_queue(db: Session = Depends(get_db)):
    return list_facts(status="pending", company=None, db=db)


def _decide(fact_id: int, decision: str, db: Session) -> dict:
    f = db.get(Fact, fact_id)
    if not f:
        raise HTTPException(404, "Fact not found")
    if f.status != "pending":
        raise HTTPException(409, f"Only pending facts can be reviewed (this one is {f.status}).")
    f.status, f.reviewed_at = decision, utcnow()
    audit.log(db, "human", f"fact_{decision}", "fact", f.id, field=f.field, value=f.value)
    db.commit()
    return fact_out(f)


@app.post("/facts/{fact_id}/approve")
def approve(fact_id: int, db: Session = Depends(get_db)):
    return _decide(fact_id, "approved", db)


@app.post("/facts/{fact_id}/reject")
def reject(fact_id: int, db: Session = Depends(get_db)):
    return _decide(fact_id, "rejected", db)


@app.get("/snapshots/{snapshot_id}")
def get_snapshot(snapshot_id: int, db: Session = Depends(get_db)):
    s = db.get(PageSnapshot, snapshot_id)
    if not s:
        raise HTTPException(404, "Snapshot not found")
    return {"id": s.id, "run_id": s.run_id, "url": s.url, "fetched_at": s.fetched_at,
            "http_status": s.http_status, "text_sha256": s.text_sha256, "text": s.text}


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)


@app.post("/ask")
def ask(body: AskIn, db: Session = Depends(get_db), llm=Depends(get_llm)):
    return ask_mod.answer(db, llm, body.question)


@app.get("/audit")
def audit_log(limit: int = 200, db: Session = Depends(get_db)):
    rows = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(min(limit, 1000))).all()
    return [{"id": a.id, "at": a.at, "actor": a.actor, "action": a.action, "entity": a.entity,
             "entity_id": a.entity_id, "details": a.details} for a in rows]
