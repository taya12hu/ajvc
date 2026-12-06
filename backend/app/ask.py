"""Answer questions using approved facts only (ARCHITECTURE.md section 6)."""
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit
from .llm import LLM
from .models import Company, Fact

NOT_FOUND = "Not in the fact book."

ASK_SYSTEM = f"""You answer questions about ajvc's portfolio companies using ONLY the numbered facts given.
- Cite every claim with the fact id in square brackets, e.g. [F12].
- Do not use outside knowledge. Do not guess, rank, judge or predict.
- If the facts do not answer the question, reply exactly: {NOT_FOUND}"""

_CITE = re.compile(r"\[F(\d+)\]")


def answer(db: Session, llm: LLM, question: str) -> dict:
    rows = db.execute(
        select(Fact, Company.name).join(Company).where(Fact.status == "approved").order_by(Fact.id)
    ).all()
    if not rows:
        result = {"answer": NOT_FOUND, "citations": [], "removed_citations": [],
                  "note": "There are no approved facts yet."}
        audit.log(db, "system", "ask", "question", None, question=question, cited=[], removed=[])
        db.commit()
        return result

    facts = {f.id: (f, name) for f, name in rows}
    fact_lines = "\n".join(f"[F{f.id}] {name} | {f.field}: {f.value}" for f, name in rows)
    resp = llm.complete(ASK_SYSTEM, [{"role": "user", "content": f"Facts:\n{fact_lines}\n\nQuestion: {question}"}],
                        max_tokens=800)
    text = "".join(b["text"] for b in resp.content if b["type"] == "text").strip()

    cited = [int(i) for i in _CITE.findall(text)]
    valid = [i for i in dict.fromkeys(cited) if i in facts]
    removed = sorted({i for i in cited if i not in facts})
    for i in removed:  # citations to facts that do not exist are stripped by code
        text = text.replace(f"[F{i}]", "")
    note = None
    if text.strip() != NOT_FOUND and not valid:
        # An answer with no valid citation is unsupported, so it is not shown.
        text, note = NOT_FOUND, "The model's answer cited no approved fact, so it was not shown."

    result = {
        "answer": text.strip(),
        "citations": [
            {"id": i, "company": facts[i][1], "field": facts[i][0].field, "value": facts[i][0].value,
             "source_url": facts[i][0].source_url, "quote": facts[i][0].quote}
            for i in valid
        ],
        "removed_citations": removed,
        "note": note,
    }
    audit.log(db, "system", "ask", "question", None, question=question, cited=valid, removed=removed)
    db.commit()
    return result
