"""Score the agent against eval/labels.csv and write eval/report.md.

Run from the repo root, with the same DATABASE_URL the backend uses:
  python eval/run_eval.py                 # scores approved facts (the reviewed fact book)
  python eval/run_eval.py --all-proposed  # scores everything that passed the quote check
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.db import SessionLocal, init_db  # noqa: E402
from app.evaluation import evaluate, read_labels, report_markdown  # noqa: E402


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--labels", default=str(ROOT / "eval" / "labels.csv"))
    p.add_argument("--out", default=str(ROOT / "eval" / "report.md"))
    p.add_argument("--all-proposed", action="store_true")
    a = p.parse_args()

    statuses = ("pending", "approved", "rejected") if a.all_proposed else ("approved",)
    labels = read_labels(Path(a.labels))
    if not labels:
        raise SystemExit("labels.csv has no rows yet. Fill it in by hand first (see eval/README.md).")
    init_db()
    with SessionLocal() as db:
        res = evaluate(db, labels, statuses)
    md = report_markdown(res, statuses, a.labels)
    Path(a.out).write_text(md, encoding="utf-8")
    print(md)


if __name__ == "__main__":
    main()
