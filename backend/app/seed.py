"""Load the ajvc portfolio list (backend/seed/portfolio.json) into the database.

Usage: python -m app.seed
"""
import json
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit
from .db import SessionLocal, init_db
from .models import Company

SEED_FILE = Path(__file__).resolve().parent.parent / "seed" / "portfolio.json"


def seed(db: Session) -> int:
    data = json.loads(SEED_FILE.read_text(encoding="utf-8"))
    added = 0
    for row in data["companies"]:
        if db.scalar(select(Company).where(Company.slug == row["slug"])):
            continue
        db.add(Company(**row))
        added += 1
    if added:
        audit.log(db, "system", "seed_companies", "company", None,
                  added=added, source=data["_source"], captured=data["_captured"])
    db.commit()
    return added


if __name__ == "__main__":
    init_db()
    with SessionLocal() as session:
        print(f"Added {seed(session)} companies")
