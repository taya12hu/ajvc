"""Tests for the eval script. All labels and facts here are MADE UP for testing the code;
they are not real eval data and say nothing about model accuracy."""
from sqlalchemy import select

from app.evaluation import evaluate, values_match
from app.models import Company, Fact, Run


def add(db, slug, field, value, status):
    c = db.scalar(select(Company).where(Company.slug == slug))
    run = db.scalar(select(Run).where(Run.company_id == c.id)) or Run(company_id=c.id, status="done")
    db.add(run)
    db.flush()
    db.add(Fact(company_id=c.id, run_id=run.id, field=field, value=value, source_url="u", quote="q",
                status=status, check_notes=[]))
    db.commit()


def test_values_match():
    assert values_match("Abhishek Kumar - Founder", "abhishek kumar")
    assert values_match("2024", "2024")
    assert not values_match("2021", "2024")


def test_evaluate_counts(db):
    add(db, "dialflo", "founded_year", "2024", "approved")
    add(db, "dialflo", "founder", "Someone Else - CTO", "approved")
    add(db, "dialflo", "founded_year", "2021", "auto_rejected")
    labels = [
        {"company_slug": "dialflo", "field": "founded_year", "value": "2024"},
        {"company_slug": "dialflo", "field": "founder", "value": "Abhishek Kumar - Founder"},
        {"company_slug": "slayd", "field": "founded_year", "value": "2023"},  # no run -> skipped
    ]
    res = evaluate(db, labels)
    assert res.companies == ["dialflo"]
    assert (res.n_labels, res.matched_labels) == (2, 1)
    assert (res.n_agent_facts, res.matched_facts) == (2, 1)
    assert (res.auto_rejected, res.proposed_total) == (1, 3)
    assert any(l.startswith("SKIP slayd") for l in res.lines)
    assert any(l.startswith("EXTRA") for l in res.lines)
