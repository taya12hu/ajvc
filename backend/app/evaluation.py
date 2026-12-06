"""Compare the agent's facts with hand-made labels (ARCHITECTURE.md section 8).

Labels come from eval/labels.csv, filled in by a person reading the companies' own pages.
Only companies that have labels AND at least one completed run are scored.
"""
import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .grounding import normalise
from .models import Company, Fact, Run

LABEL_COLUMNS = ["company_slug", "field", "value", "source_url", "labelled_by", "notes"]


def _tok(s: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", normalise(s)))


def values_match(a: str, b: str) -> bool:
    """Lenient text match. Every decision is printed in the report so a person can check it."""
    na, nb = normalise(a), normalise(b)
    if na == nb or na in nb or nb in na:
        return True
    ta, tb = _tok(a), _tok(b)
    return bool(ta and tb) and len(ta & tb) / len(ta | tb) >= 0.5


@dataclass
class EvalResult:
    companies: list[str]
    n_labels: int
    n_agent_facts: int
    matched_labels: int
    matched_facts: int
    auto_rejected: int
    proposed_total: int
    lines: list[str] = field(default_factory=list)

    @property
    def precision(self):
        return self.matched_facts / self.n_agent_facts if self.n_agent_facts else None

    @property
    def coverage(self):
        return self.matched_labels / self.n_labels if self.n_labels else None


def read_labels(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if (r.get("company_slug") or "").strip()]
    for r in rows:
        missing = [c for c in ("company_slug", "field", "value") if not (r.get(c) or "").strip()]
        if missing:
            raise ValueError(f"Label row missing {missing}: {r}")
    return rows


def evaluate(db: Session, labels: list[dict], statuses=("approved",)) -> EvalResult:
    """statuses: which agent facts to score. ("approved",) scores the reviewed fact book;
    ("pending", "approved", "rejected") scores everything the agent proposed that passed the quote check."""
    by_company: dict[str, list[dict]] = {}
    for r in labels:
        by_company.setdefault(r["company_slug"].strip(), []).append(r)

    res = EvalResult([], 0, 0, 0, 0, 0, 0)
    for slug, rows in sorted(by_company.items()):
        company = db.scalar(select(Company).where(Company.slug == slug))
        if not company:
            res.lines.append(f"SKIP {slug}: not in the database")
            continue
        has_run = db.scalar(select(Run.id).where(Run.company_id == company.id, Run.status == "done"))
        if not has_run:
            res.lines.append(f"SKIP {slug}: no completed run")
            continue
        res.companies.append(slug)

        all_facts = db.scalars(select(Fact).where(Fact.company_id == company.id)).all()
        res.proposed_total += len(all_facts)
        res.auto_rejected += sum(1 for f in all_facts if f.status == "auto_rejected")

        labelled_fields = {r["field"].strip() for r in rows}
        facts = [f for f in all_facts if f.status in statuses and f.field in labelled_fields]
        res.n_labels += len(rows)
        res.n_agent_facts += len(facts)

        matched_fact_ids = set()
        for r in rows:
            hits = [f for f in facts if f.field == r["field"].strip() and values_match(f.value, r["value"])]
            if hits:
                res.matched_labels += 1
                matched_fact_ids.update(f.id for f in hits)
                res.lines.append(f"FOUND  {slug}.{r['field']}: label='{r['value']}' agent='{hits[0].value}' (F{hits[0].id})")
            else:
                res.lines.append(f"MISSED {slug}.{r['field']}: label='{r['value']}'")
        res.matched_facts += len(matched_fact_ids)
        for f in facts:
            if f.id not in matched_fact_ids:
                res.lines.append(f"EXTRA  {slug}.{f.field}: agent='{f.value}' (F{f.id}) matches no label; check by hand")
    return res


def report_markdown(res: EvalResult, statuses, labels_path: str) -> str:
    pct = lambda x: "n/a" if x is None else f"{x:.0%}"  # noqa: E731
    out = [
        "# Eval report",
        "",
        f"- Labels file: `{labels_path}`",
        f"- Scored facts with status: {', '.join(statuses)}",
        f"- Based on **{res.n_labels} labels** across **{len(res.companies)} companies**: {', '.join(res.companies) or 'none'}",
        "",
        "| Metric | Value | Meaning |",
        "|---|---|---|",
        f"| Precision | {pct(res.precision)} ({res.matched_facts}/{res.n_agent_facts}) | Agent facts in labelled fields that match a label |",
        f"| Coverage | {pct(res.coverage)} ({res.matched_labels}/{res.n_labels}) | Labels the agent found |",
        f"| Quote-check rejections | {res.auto_rejected}/{res.proposed_total} | Proposed facts whose quote was not on the page |",
        "",
        "Matching is lenient text overlap, so read every line below before trusting the numbers.",
        "An EXTRA fact is not necessarily wrong: it may be true but missing from the labels.",
        "",
        "```",
        *res.lines,
        "```",
    ]
    return "\n".join(out) + "\n"
