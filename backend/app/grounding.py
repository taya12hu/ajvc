"""The deterministic check that keeps the model from making facts up.

A fact passes only if its quote appears, word for word (after light normalising),
in the stored text of a page fetched during the same run.
"""
import re
import unicodedata
from dataclasses import dataclass, field

MIN_QUOTE_WORDS = 4

_REPLACEMENTS = {
    "‘": "'", "’": "'", "‛": "'", "′": "'",
    "“": '"', "”": '"', "‟": '"',
    "–": "-", "—": "-", "−": "-",
    " ": " ",
}
_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "its", "their",
    "has", "have", "was", "were", "who", "which", "into", "our", "your", "you",
}


def normalise(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    for k, v in _REPLACEMENTS.items():
        s = s.replace(k, v)
    s = s.lower()
    return re.sub(r"\s+", " ", s).strip()


def _tokens(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", normalise(s))


@dataclass
class CheckResult:
    passed: bool
    reasons: list[str] = field(default_factory=list)   # why it failed (hard checks)
    warnings: list[str] = field(default_factory=list)  # shown to the human reviewer (soft check)


def check_fact(value: str, quote: str, source_url: str, fetched_pages: dict[str, str]) -> CheckResult:
    """fetched_pages maps URL -> stored page text for pages fetched in this run."""
    reasons: list[str] = []
    if source_url not in fetched_pages:
        reasons.append("source_url was not fetched in this run")
    if len(quote.split()) < MIN_QUOTE_WORDS:
        reasons.append(f"quote is shorter than {MIN_QUOTE_WORDS} words")
    if not reasons and normalise(quote) not in normalise(fetched_pages[source_url]):
        reasons.append("quote not found word-for-word in the stored page text")
    if reasons:
        return CheckResult(False, reasons)

    # Soft check: the value should be supported by words in the quote.
    warnings: list[str] = []
    quote_tokens = set(_tokens(quote))
    value_tokens = [t for t in _tokens(value) if len(t) >= 3 and t not in _STOPWORDS]
    numbers = [t for t in _tokens(value) if t.isdigit()]
    missing_numbers = [n for n in numbers if n not in quote_tokens]
    if missing_numbers:
        warnings.append(f"numbers in value not found in quote: {', '.join(missing_numbers)}")
    if value_tokens:
        found = sum(1 for t in value_tokens if t in quote_tokens)
        if found / len(value_tokens) < 0.6:
            warnings.append("most words in the value do not appear in the quote; check it is not a paraphrase")
    return CheckResult(True, [], warnings)
