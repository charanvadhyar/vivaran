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
    assert "It pays ₹18–25 LPA." in text and "close 12 December" in text and "medhas.app" in text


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
