"""Run the agent from the command line.

  python -m app.cli run dialflo            # one company
  python -m app.cli run --first 5          # first 5 companies (alphabetical)
"""
import argparse

from sqlalchemy import select

from .agent import run_agent
from .db import SessionLocal, init_db
from .fetcher import Fetcher
from .llm import make_llm
from .models import Company, Run
from .seed import seed


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("slug", nargs="?")
    r.add_argument("--first", type=int)
    args = p.parse_args()

    init_db()
    llm = make_llm()
    with SessionLocal() as db:
        seed(db)
        q = select(Company).order_by(Company.name)
        if args.slug:
            q = q.where(Company.slug == args.slug)
        companies = db.scalars(q).all()[: args.first] if args.first else db.scalars(q).all()
        if not companies:
            raise SystemExit("No matching company. Slugs are in backend/seed/portfolio.json.")
        for c in companies:
            run = Run(company_id=c.id, status="queued")
            db.add(run)
            db.commit()
            run = run_agent(db, run.id, llm, Fetcher())
            print(f"{c.slug}: {run.status}, pages={run.pages_fetched}, not_found={run.not_found}"
                  + (f", error={run.error}" if run.error else ""))


if __name__ == "__main__":
    main()
