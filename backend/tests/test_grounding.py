from app.grounding import check_fact, normalise

PAGE = {"https://a.com/p": "In 2024, he founded Dialflo to build voice-first AI agents for frontline industries."}


def test_exact_quote_passes():
    r = check_fact("2024", "In 2024, he founded Dialflo", "https://a.com/p", PAGE)
    assert r.passed and r.warnings == []


def test_changed_quote_fails():
    r = check_fact("2021", "In 2021, he founded Dialflo", "https://a.com/p", PAGE)
    assert not r.passed
    assert "quote not found word-for-word in the stored page text" in r.reasons


def test_unfetched_source_fails():
    r = check_fact("2024", "In 2024, he founded Dialflo", "https://other.com", PAGE)
    assert not r.passed and "source_url was not fetched in this run" in r.reasons


def test_short_quote_fails():
    r = check_fact("2024", "In 2024", "https://a.com/p", PAGE)
    assert not r.passed


def test_curly_quotes_and_spacing_are_normalised():
    page = {"u": "Abhishek Kumar is an IIT Kharagpur ’16 graduate"}
    assert check_fact("Abhishek Kumar", "abhishek  kumar is an IIT Kharagpur '16", "u", page).passed
    assert normalise("A—B") == "a-b"


def test_soft_check_warns_on_unsupported_value():
    r = check_fact("Raised $10M Series A", "In 2024, he founded Dialflo", "https://a.com/p", PAGE)
    assert r.passed  # quote is real...
    assert r.warnings  # ...but the value is not supported by it, so the reviewer is warned
