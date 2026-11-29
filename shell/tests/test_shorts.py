"""The Shorts template: what is said comes only from the posting, and missing fields are left out."""

from cevg_shell import shorts


def posting(**over):
    p = {"company": {"name": "Orbit", "stage": "seed"}, "title": "AI Engineer", "kind": "job",
         "location": "Remote (India)", "pay": "₹18–25 LPA", "skills": ["Python", "LLMs", "RAG"],
         "summary": "Own the pipeline. Ship evals.", "apply": {"method": "link"}, "deadline": "2026-12-12"}
    p.update(over)
    return p


def said(p):
    beats = shorts.plan(shorts.Posting.read(p, "https://medhas.app/jobs/x"), shorts.Brand())
    return " ".join(s for b in beats for s in b.say), [b.name for b in beats]


def test_full_posting():
    text, names = said(posting())
    assert names == ["hook", "role", "about", "skills", "apply"]
    assert "It pays ₹18–25 LPA." in text and "close 12 December" in text and "link in bio" in text


def test_missing_fields_are_not_mentioned():
    text, names = said(posting(pay=None, location="", skills=[], summary=None, deadline=None))
    assert "pay" not in text.lower() and "close" not in text
    assert names == ["hook", "role", "apply"]


def test_required_fields():
    for bad in ({"company": {"name": ""}, "title": "X"}, {"company": {"name": "A"}, "title": ""}, "text"):
        try:
            shorts.Posting.read(bad, "")
        except shorts.ShortError:
            continue
        raise AssertionError(bad)


def test_text_is_cleaned_and_capped():
    p = shorts.Posting.read(posting(title="A\x00B\n\tC" + "x" * 200), "javascript:alert(1)")
    assert "\x00" not in p.title and len(p.title) <= 81 and p.posting_url == ""


def test_money_is_spoken():
    assert shorts.speakable("It pays ₹18–25 LPA.") == "It pays 18 to 25 lakh rupees per annum."
    assert shorts.speakable("It pays $120k–$150k.") == "It pays 120 to 150 thousand dollars."
    assert shorts.speakable("It pays ₹30k/month.") == "It pays 30 thousand rupees a month."
    assert shorts.speakable("Remote (India).") == "Remote, India."


def test_brand_colours_fall_back():
    b = shorts.Brand.read({"colors": {"base": "red", "accent": "#C6F432"}})
    assert b.base == (11, 11, 12) and b.accent == (198, 244, 50)


def test_written_lines_are_checked_against_the_posting():
    from cevg_shell import shorts_writer as w
    p = shorts.Posting.read(posting(), "https://medhas.app/jobs/x")
    good = {"hook": "Want to build AI that ships?", "hook_screen": "wants an AI Engineer",
            "role": ["Orbit needs an AI Engineer.", "It's Remote (India) and pays ₹18–25 LPA."],
            "work": ["You'll own the pipeline."], "skills": "Bring Python, LLMs and RAG.",
            "cta": ["Applications close 12 December.", "Tap the link in bio."]}
    assert w.check(good, p, shorts.Brand(), 70) == []
    bad = dict(good, hook="Orbit pays ₹40 LPA with free laptops in Bangalore.", cta=["Apply at orbit.ai today."])
    problems = " ".join(w.check(bad, p, shorts.Brand(), 70))
    for word in ("40", "free", "Bangalore", "link in bio", "links"):
        assert word in problems
    no_pay = shorts.Posting.read(posting(pay=None, deadline=None), "")
    problems = " ".join(w.check(good, no_pay, shorts.Brand(), 70))
    assert "no pay" in problems and "no deadline" in problems


def test_without_a_key_the_template_is_used(monkeypatch):
    from cevg_shell import shorts_writer as w
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert w.write(shorts.Posting.read(posting(), ""), shorts.Brand(), 30) is None
