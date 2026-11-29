"""Shorts: a job or internship posting, made into a vertical video for Reels and Shorts.

This is a fixed template, not a script written by a model. Every word on screen and
in the narration comes from the posting's own fields, placed into sentences written
here, so text in a posting is only ever shown and read out, never followed. A field
that is missing is left out: no pay, no mention of pay.

The video is 1080 x 1920, 30 frames a second, H.264 with AAC sound, 15 to 60 seconds:

    1. hook     the company's logo and name, and whether it is a job or an internship
    2. role     the title, where it is, the pay
    3. about    the summary, one short line at a time
    4. skills   the skills asked for
    5. apply    how to apply, a QR code to the posting, and the posting's link

Chalk, the Vivaran host, stands in the bottom-left corner and talks: his mouth
follows the loudness of the narration, and the words appear in his speech bubble.
His sprites are rendered in Blender (shorts_assets/chalk/chalk_blender.py).

    from cevg_shell import shorts
    result = shorts.make(posting, options, voice, cache_dir, out_mp4, out_jpg)

Needs Pillow, numpy, qrcode and ffmpeg.
"""

from __future__ import annotations

import io
import ipaddress
import math
import re
import socket
import subprocess
import unicodedata
import urllib.parse
import urllib.request
import wave
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from .voice import Cache

W, H, FPS = 1080, 1920, 30
RATE = 48000
ASSETS = Path(__file__).resolve().parent / "shorts_assets"
MIN_SECONDS, MAX_SECONDS = 15.0, 60.0

# Where the platforms draw their own buttons and captions: keep text out of these.
SAFE_TOP, SAFE_BOTTOM, SAFE_RIGHT = 210, 1660, 940
LEFT = 72

KIND_LABEL = {"job": "JOB", "internship": "INTERNSHIP", "fellowship": "FELLOWSHIP", "contract": "CONTRACT",
              "freelance": "FREELANCE", "part-time": "PART-TIME", "gig": "GIG"}


class ShortError(ValueError):
    """The posting or options cannot be made into a video; the message says why."""


# ---------------------------------------------------------------- the posting

def _clean(value: Any, limit: int) -> str:
    """Text from the posting: no control characters, one line, at most `limit` characters."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFC", str(value))
    text = "".join(ch if unicodedata.category(ch)[0] != "C" else " " for ch in text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(",;:-–") + "…"
    return text


def _url(value: Any) -> str:
    text = _clean(value, 500)
    if not text:
        return ""
    parts = urllib.parse.urlsplit(text)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""
    return text


def _hex(value: Any, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", str(value or "").strip())
    if not m:
        return fallback
    h = m.group(1)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


@dataclass
class Posting:
    company: str
    title: str
    kind: str = "job"
    logo_url: str = ""
    website: str = ""
    stage: str = ""
    location: str = ""
    pay: str = ""
    skills: list[str] = field(default_factory=list)
    summary: str = ""
    apply_method: str = "link"
    apply_email: str = ""
    deadline: date | None = None
    deadline_text: str = ""
    posting_url: str = ""

    @classmethod
    def read(cls, posting: dict[str, Any], posting_url: str) -> "Posting":
        if not isinstance(posting, dict):
            raise ShortError("`posting` must be an object")
        company = posting.get("company") or {}
        if isinstance(company, str):
            company = {"name": company}
        if not isinstance(company, dict):
            raise ShortError("`posting.company` must be an object with a `name`")
        name = _clean(company.get("name"), 48)
        title = _clean(posting.get("title"), 80)
        if not name:
            raise ShortError("`posting.company.name` is required")
        if not title:
            raise ShortError("`posting.title` is required")
        kind = _clean(posting.get("kind"), 20).lower() or "job"
        skills_in = posting.get("skills") or []
        if not isinstance(skills_in, list):
            raise ShortError("`posting.skills` must be a list of strings")
        skills = []
        for s in skills_in[:12]:
            s = _clean(s, 24)
            if s and s.lower() not in (x.lower() for x in skills):
                skills.append(s)
        apply = posting.get("apply") or {}
        if not isinstance(apply, dict):
            apply = {}
        deadline, deadline_text = None, ""
        raw = _clean(posting.get("deadline"), 40)
        if raw:
            try:
                deadline = date.fromisoformat(raw[:10])
            except ValueError:
                deadline_text = raw
        return cls(
            company=name, title=title, kind=kind,
            logo_url=_url(company.get("logo_url")), website=_url(company.get("website")),
            stage=_clean(company.get("stage"), 24), location=_clean(posting.get("location"), 48),
            pay=_clean(posting.get("pay"), 36), skills=skills, summary=_clean(posting.get("summary"), 700),
            apply_method=_clean(apply.get("method"), 12).lower() or "link",
            apply_email=_clean(apply.get("email"), 80) if apply.get("email") else "",
            deadline=deadline, deadline_text=deadline_text, posting_url=_url(posting_url),
        )


@dataclass
class Brand:
    name: str = "Medhas"
    logo_url: str = ""
    base: tuple[int, int, int] = (11, 11, 12)
    ink: tuple[int, int, int] = (255, 255, 255)
    accent: tuple[int, int, int] = (198, 244, 50)

    @classmethod
    def read(cls, brand: Any) -> "Brand":
        brand = brand if isinstance(brand, dict) else {}
        colors = brand.get("colors") if isinstance(brand.get("colors"), dict) else {}
        b = cls()
        return cls(name=_clean(brand.get("name"), 24) or b.name, logo_url=_url(brand.get("logo_url")),
                   base=_hex(colors.get("base"), b.base), ink=_hex(colors.get("ink"), b.ink),
                   accent=_hex(colors.get("accent"), b.accent))


# ---------------------------------------------------------------- what is said

_AMOUNT = r"(?:([₹$€£])\s*)?(\d[\d,]*(?:\.\d+)?)\s*(k|K|L|lakhs?|Cr|crores?|LPA)?(?![\w])"
_MONEY = re.compile(_AMOUNT + r"(?:\s*(?:–|—|-|to)\s*" + _AMOUNT + ")?")
_CURRENCY = {"₹": "rupees", "$": "dollars", "€": "euros", "£": "pounds"}
_SCALE = {"k": "thousand", "K": "thousand", "L": "lakh", "lakh": "lakh", "lakhs": "lakh", "Cr": "crore",
          "crore": "crore", "crores": "crore", "LPA": "lakh"}


def speakable(text: str) -> str:
    """Write money and ranges the way a voice should say them; numbers become words later
    (gnani.spoken). `₹18–25 LPA` -> `18 to 25 lakh rupees per annum`, `$120k–$150k` ->
    `120 to 150 thousand dollars`, `4-6 LPA` -> `4 to 6 lakh rupees per annum`."""

    def money(m: re.Match) -> str:
        cur1, n1, s1, cur2, n2, s2 = m.groups()
        cur = cur1 or cur2
        scale = s2 if n2 else s1
        if not cur and not scale and not n2:
            return m.group(0)
        if not cur and scale == "LPA":
            cur = "₹"
        lpa = "LPA" in (s1, s2)
        first = n1 + (f" {_SCALE[s1]}" if s1 and n2 and _SCALE[s1] != _SCALE.get(s2 or "", "") else "")
        said = f"{first} to {n2}" if n2 else first
        if scale:
            said += f" {_SCALE[scale]}"
        if cur:
            said += f" {_CURRENCY[cur]}"
        if lpa:
            said += " per annum"
        return said

    t = _MONEY.sub(money, text)
    t = re.sub(r"(\d)\s*[–—-]\s*(?=\d)", r"\1 to ", t)
    t = re.sub(r"\bCTC\b", "C T C", t)
    t = re.sub(r"\s*/\s*(?:month|mo|mon)\b", " a month", t, flags=re.I)
    t = re.sub(r"\s*/\s*(?:year|yr|annum)\b", " a year", t, flags=re.I)
    t = re.sub(r"\s*/\s*(?:hour|hr)\b", " an hour", t, flags=re.I)
    t = re.sub(r"\bINR\b", "rupees", t)
    t = re.sub(r"\bUSD\b", "dollars", t)
    t = re.sub(r"\s*\(([^)]*)\)", r", \1", t)  # "Remote (India)" -> "Remote, India"
    t = t.replace("&", " and ").replace(" / ", " or ").replace("+", " plus ")
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _sentences(text: str, words_each: int = 26) -> list[str]:
    """The summary as short sentences, each ending in a full stop."""
    out = []
    for s in re.split(r"(?<=[.!?…])\s+", text):
        s = s.strip().rstrip("…").strip()
        if not s:
            continue
        words = s.split()
        if len(words) > words_each:
            s = " ".join(words[:words_each]).rstrip(",;:-–")
        if s[-1] not in ".!?":
            s += "."
        out.append(s)
    return out


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _when(d: date) -> str:
    return f"{d.day} {d.strftime('%B')}"


def _short_link(url: str) -> str:
    p = urllib.parse.urlsplit(url)
    host = p.netloc.removeprefix("www.")
    path = p.path.rstrip("/")
    text = host + path
    return text if len(text) <= 38 else host + "/…" + path[-(36 - len(host)):]


@dataclass
class Beat:
    name: str
    say: list[str]               # the sentences, as shown in the bubble
    pose: str
    audio: np.ndarray | None = None
    start: float = 0.0
    length: float = 0.0
    words: list[tuple[str, float, float]] = field(default_factory=list)  # word, start, end (in the beat)


def plan(p: Posting, brand: Brand) -> list[Beat]:
    noun = {"internship": "internship", "fellowship": "fellowship", "contract": "contract role",
            "freelance": "freelance gig", "gig": "gig", "part-time": "part-time role"}.get(p.kind, "role")
    beats = [Beat("hook", [f"New {noun} at {p.company}."], "hello")]
    role = [f"{p.title}."]
    if p.location:
        role.append(f"{p.location}.")
    if p.pay:
        role.append(f"It pays {p.pay}.")
    beats.append(Beat("role", role, "point"))
    about = _sentences(p.summary)[:4]
    if about:
        beats.append(Beat("about", about, "rest"))
    if p.skills:
        beats.append(Beat("skills", [f"You'll need {_join(p.skills[:5])}."], "think"))
    if p.apply_method == "email" and p.apply_email:
        how = ["Apply by email; the address is behind the link in bio."]
    else:
        how = ["Apply with the link in bio."]
    if p.deadline:
        how.append(f"Applications close {_when(p.deadline)}.")
    how.append("Or scan the code on screen.")
    beats.append(Beat("apply", how, "cheer"))
    return beats


# ---------------------------------------------------------------- sound

def _read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        rate, width, channels = w.getframerate(), w.getsampwidth(), w.getnchannels()
        raw = w.readframes(w.getnframes())
    if width != 2:
        raise ShortError("the voice sent audio in an unexpected format")
    a = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        a = a.reshape(-1, channels).mean(axis=1)
    if rate != RATE:
        n = int(len(a) * RATE / rate)
        a = np.interp(np.linspace(0, len(a) - 1, n), np.arange(len(a)), a).astype(np.float32)
    # Trim the silence the voice leaves at either end, keeping a breath.
    loud = np.flatnonzero(np.abs(a) > 0.01)
    if len(loud):
        a = a[max(0, loud[0] - int(0.03 * RATE)): loud[-1] + int(0.08 * RATE)]
    return a


def _speak(beat: Beat, voice, cache: Cache, language: str) -> None:
    parts, gap = [], np.zeros(int(0.18 * RATE), dtype=np.float32)
    timings: list[tuple[str, float, float]] = []
    at = 0.0
    for sentence in beat.say:
        clip = _read_wav(cache.get(voice, speakable(sentence), language))
        seconds = len(clip) / RATE
        words = sentence.split()
        weights = [max(2, len(re.sub(r"\W", "", w))) for w in words]
        total, t = sum(weights), at
        for w, k in zip(words, weights):
            d = seconds * k / total
            timings.append((w, t, t + d))
            t += d
        parts += [clip, gap]
        at += seconds + len(gap) / RATE
    beat.audio = np.concatenate(parts[:-1]) if parts else np.zeros(RATE, dtype=np.float32)
    beat.words = timings


def _fit(beats: list[Beat], target: float, voice, cache: Cache, language: str) -> None:
    """Speak every beat, then drop summary sentences until the video fits the target."""
    for b in beats:
        _speak(b, voice, cache, language)

    def total() -> float:
        return sum(len(b.audio) / RATE + PAD.get(b.name, 0.5) for b in beats) + 0.6

    limit = min(MAX_SECONDS, max(MIN_SECONDS, target) + 4)  # a few seconds over beats cutting a sentence
    about = next((b for b in beats if b.name == "about"), None)
    while total() > limit and about and len(about.say) > 1:
        about.say.pop()
        _speak(about, voice, cache, language)
    if total() > MAX_SECONDS and about:
        beats.remove(about)
    skills = next((b for b in beats if b.name == "skills"), None)
    if total() > MAX_SECONDS and skills:
        beats.remove(skills)
    if total() > MAX_SECONDS:
        raise ShortError("the narration is longer than 60 seconds even without the summary")
    at = 0.0
    for b in beats:
        b.start = at
        b.length = len(b.audio) / RATE + PAD.get(b.name, 0.5)
        at += b.length
    short = MIN_SECONDS - at
    beats[-1].length += 0.6 + max(0.0, short)


PAD = {"hook": 0.45, "role": 0.7, "about": 0.6, "skills": 0.7, "apply": 1.4}


def _track(beats: list[Beat], seconds: float) -> np.ndarray:
    out = np.zeros(int(math.ceil(seconds * RATE)) + RATE, dtype=np.float32)
    for b in beats:
        lead = 0.25 if b.name != "hook" else 0.15
        i = int((b.start + lead) * RATE)
        out[i:i + len(b.audio)] += b.audio
        b.words = [(w, s + lead, e + lead) for w, s, e in b.words]
    return np.clip(out[:int(seconds * RATE)], -1, 1)


def _mouths(track: np.ndarray, frames: int) -> list[str]:
    hop = RATE // FPS
    level = np.array([np.sqrt(np.mean(track[i * hop:(i + 1) * hop] ** 2) + 1e-12) for i in range(frames)])
    peak = np.percentile(level[level > 1e-4], 90) if np.any(level > 1e-4) else 1.0
    shapes, last = [], "closed"
    for i, v in enumerate(level / max(peak, 1e-6)):
        shape = "open" if v > 0.55 else "mid" if v > 0.18 else "closed"
        # never hold the same open shape for long: alternate so the mouth visibly moves
        if shape != "closed" and shape == last and i % 4 == 0:
            shape = "mid" if shape == "open" else "open"
        shapes.append(shape)
        last = shape
    return shapes


# ---------------------------------------------------------------- pictures

def _font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(ASSETS / "fonts" / f"Geist-{weight}.ttf"), size)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, width: int, lines: int) -> list[str]:
    words, out, line = text.split(), [], ""
    for w in words:
        trial = f"{line} {w}".strip()
        if draw.textlength(trial, font=font) <= width or not line:
            line = trial
        else:
            out.append(line)
            line = w
    if line:
        out.append(line)
    if len(out) > lines:
        out = out[:lines]
        last = out[-1]
        while last and draw.textlength(last + "…", font=font) > width:
            last = last[:-1]
        out[-1] = last.rstrip(" ,;:") + "…"
    # a single word wider than the box: shrink by cutting
    out = [l if draw.textlength(l, font=font) <= width else _cut(draw, l, font, width) for l in out]
    return out


def _cut(draw, text, font, width) -> str:
    while text and draw.textlength(text + "…", font=font) > width:
        text = text[:-1]
    return text + "…"


def _fit_font(draw, text, weight, size, width, lines, smallest) -> tuple[ImageFont.FreeTypeFont, list[str]]:
    while True:
        font = _font(weight, size)
        wrapped = _wrap(draw, text, font, width, 99)
        if len(wrapped) <= lines or size <= smallest:
            return font, _wrap(draw, text, font, width, lines)
        size -= 4


def _rgba(c: tuple[int, int, int], a: int = 255) -> tuple[int, int, int, int]:
    return (*c, a)


def _mix(a, b, t):
    return tuple(int(round(x + (y - x) * t)) for x, y in zip(a, b))


def _round(im: Image.Image, radius: int) -> Image.Image:
    mask = Image.new("L", im.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, im.width - 1, im.height - 1), radius, fill=255)
    out = im.convert("RGBA")
    out.putalpha(Image.fromarray(np.minimum(np.array(out.getchannel("A")), np.array(mask))))
    return out


def fetch_image(url: str, *, limit: int = 3_000_000, timeout: float = 6.0) -> Image.Image | None:
    """A logo from the web, or None. Only https, only public addresses, at most `limit` bytes,
    only raster images Pillow can read; redirects are checked the same way."""
    class Check(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            _public(newurl)
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    try:
        _public(url)
        opener = urllib.request.build_opener(Check)
        req = urllib.request.Request(url, headers={"User-Agent": "Vivaran-Shorts/1 (+logo fetch)"})
        with opener.open(req, timeout=timeout) as r:
            data = r.read(limit + 1)
        if len(data) > limit:
            return None
        im = Image.open(io.BytesIO(data))
        if im.format not in ("PNG", "JPEG", "WEBP", "GIF", "ICO", "BMP"):
            return None
        if im.width * im.height > 25_000_000:
            return None
        im.load()
        return im.convert("RGBA")
    except Exception:
        return None


def _public(url: str) -> None:
    p = urllib.parse.urlsplit(url)
    if p.scheme != "https" or not p.hostname or (p.port not in (None, 443)):
        raise ValueError("only https on the usual port")
    for info in socket.getaddrinfo(p.hostname, 443, proto=socket.IPPROTO_TCP):
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise ValueError("not a public address")


def _badge(text: str, size: int, brand: Brand) -> Image.Image:
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, size - 1, size - 1), size // 4, fill=_rgba(brand.accent))
    letter = (text[:1] or "?").upper()
    f = _font("Black", int(size * 0.56))
    d.text((size / 2, size / 2 + size * 0.02), letter, font=f, fill=_rgba(brand.base), anchor="mm")
    return im


def _logo_tile(logo: Image.Image | None, name: str, size: int, brand: Brand) -> Image.Image:
    """The company logo on a white rounded tile (most logos are drawn for white), or a letter badge."""
    if logo is None or max(logo.size) < 64:  # a favicon blown up looks worse than a letter
        return _badge(name, size, brand)
    tile = Image.new("RGBA", (size, size), (255, 255, 255, 255))
    pad = int(size * 0.14)
    im = logo.copy()
    bbox = im.getchannel("A").getbbox()
    if bbox:
        im = im.crop(bbox)
    scale = min((size - 2 * pad) / im.width, (size - 2 * pad) / im.height)
    im = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))), Image.LANCZOS)
    tile.alpha_composite(im, ((size - im.width) // 2, (size - im.height) // 2))
    return _round(tile, size // 4)


def _shadow(im: Image.Image, radius: int = 24, alpha: int = 120, offset: int = 14) -> tuple[Image.Image, int]:
    pad = radius * 2
    sh = Image.new("RGBA", (im.width + 2 * pad, im.height + 2 * pad + offset), (0, 0, 0, 0))
    a = im.getchannel("A").point(lambda v: v * alpha // 255)
    blk = Image.new("RGBA", im.size, (0, 0, 0, 255))
    blk.putalpha(a)
    sh.alpha_composite(blk, (pad, pad + offset))
    sh = sh.filter(ImageFilter.GaussianBlur(radius))
    sh.alpha_composite(im, (pad, pad))
    return sh, pad


@dataclass
class Layer:
    image: Image.Image
    x: int
    y: int
    at: float          # seconds into the beat when it appears
    rise: int = 36     # how far it slides up as it appears


def _pill(text: str, font, fg, bg, pad_x=26, pad_y=14, outline=None) -> Image.Image:
    d = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    w = int(d.textlength(text, font=font))
    asc, desc = font.getmetrics()
    h = asc + desc
    im = Image.new("RGBA", (w + 2 * pad_x, h + 2 * pad_y), (0, 0, 0, 0))
    dd = ImageDraw.Draw(im)
    dd.rounded_rectangle((0, 0, im.width - 1, im.height - 1), im.height // 2, fill=bg, outline=outline,
                         width=3 if outline else 0)
    dd.text((pad_x, pad_y), text, font=font, fill=fg)
    return im


def _text(lines: list[str], font, fill, spacing: float = 1.12, width: int | None = None) -> Image.Image:
    d = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    asc, desc = font.getmetrics()
    step = int((asc + desc) * spacing)
    w = width or max(int(d.textlength(l, font=font)) for l in lines) + 4
    im = Image.new("RGBA", (w, step * (len(lines) - 1) + asc + desc), (0, 0, 0, 0))
    dd = ImageDraw.Draw(im)
    for i, l in enumerate(lines):
        dd.text((0, i * step), l, font=font, fill=fill)
    return im


class Composer:
    def __init__(self, posting: Posting, brand: Brand, logo: Image.Image | None, brand_logo: Image.Image | None,
                 hook_screen: str = ""):
        self.p, self.b = posting, brand
        self.hook_screen = hook_screen
        self.logo, self.brand_logo = logo, brand_logo
        self.muted = _mix(brand.ink, brand.base, 0.42)
        self.card = _mix(brand.base, brand.ink, 0.07)
        self.line = _mix(brand.base, brand.ink, 0.16)
        self.d = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
        self.sprites = self._sprites()
        self.background = self._background()

    # -- fixed parts

    def _sprites(self) -> dict[str, Image.Image]:
        out = {}
        for f in (ASSETS / "chalk").glob("*.png"):
            out[f.stem] = ImageOps.mirror(Image.open(f).convert("RGBA"))  # he stands on the left, facing in
        return out

    def _background(self) -> Image.Image:
        b = self.b
        im = Image.new("RGBA", (W, H), _rgba(b.base))
        # a soft accent glow behind the content, and a faint dot grid
        glow = Image.new("L", (W, H), 0)
        ImageDraw.Draw(glow).ellipse((W - 700, -420, W + 420, 640), fill=30)
        glow = glow.filter(ImageFilter.GaussianBlur(170))
        im = Image.composite(Image.new("RGBA", (W, H), _rgba(b.accent)), im, glow)
        dots = ImageDraw.Draw(im)
        dot = _rgba(_mix(b.base, b.ink, 0.07))
        for y in range(SAFE_TOP + 150, 1200, 48):
            for x in range(LEFT, W - LEFT + 1, 48):
                dots.ellipse((x - 2, y - 2, x + 2, y + 2), fill=dot)
        # header: the brand, and what kind of posting this is
        d = ImageDraw.Draw(im)
        x, y = LEFT, SAFE_TOP + 10
        if self.brand_logo is not None:
            mark = self.brand_logo.copy()
            mark.thumbnail((64, 64), Image.LANCZOS)
            im.alpha_composite(mark, (x, y + (64 - mark.height) // 2))
            x += mark.width + 18
        d.text((x, y + 32), b.name, font=_font("Bold", 40), fill=_rgba(b.ink), anchor="lm")
        label = KIND_LABEL.get(self.p.kind, self.p.kind.upper()[:14] or "JOB")
        pill = _pill(label, _font("Bold", 30), _rgba(b.base), _rgba(b.accent), 24, 12)
        im.alpha_composite(pill, (min(SAFE_RIGHT, W - LEFT) - pill.width, y + 32 - pill.height // 2))
        # the floor shadow under Chalk
        sh = Image.new("L", (W, H), 0)
        cx, cy = self._chalk_xy()
        sw = self.sprites["rest.closed"].width
        ImageDraw.Draw(sh).ellipse((cx + sw * 0.22, cy + 462, cx + sw * 0.78, cy + 492), fill=150)
        sh = sh.filter(ImageFilter.GaussianBlur(10))
        im = Image.composite(Image.new("RGBA", (W, H), (0, 0, 0, 255)), im, sh)
        return im

    def _chalk_xy(self) -> tuple[int, int]:
        return 22, 1188

    # -- the content of each beat

    def layers(self, beat: Beat) -> list[Layer]:
        return getattr(self, f"_{beat.name}")(beat)

    def _context(self) -> list[Layer]:
        """A small reminder of whose posting this is, at the top of the later beats."""
        tile = _logo_tile(self.logo, self.p.company, 76, self.b)
        f = _font("SemiBold", 34)
        line = _wrap(self.d, f"{self.p.company} · {self.p.title}", f, SAFE_RIGHT - LEFT - 100, 1)[0]
        text = _text([line], f, _rgba(self.muted))
        return [Layer(tile, LEFT, 360, 0.0, 0), Layer(text, LEFT + 96, 360 + (76 - text.height) // 2, 0.0, 0)]

    def _hook(self, beat: Beat) -> list[Layer]:
        b, p = self.b, self.p
        tile, pad = _shadow(_logo_tile(self.logo, p.company, 300, b), 28, 140)
        out = [Layer(tile, (W - 300) // 2 - pad, 400 - pad, 0.05, 60)]
        font, lines = _fit_font(self.d, p.company, "Black", 112, SAFE_RIGHT - LEFT, 2, 64)
        name = _text(lines, font, _rgba(b.ink), 1.02)
        out.append(Layer(name, (W - name.width) // 2, 760, 0.25))
        verb = {"internship": "wants an intern", "fellowship": "has a fellowship", "contract": "needs a contractor",
                "freelance": "needs a freelancer"}.get(p.kind, "is hiring")
        if self.hook_screen:
            vf, vlines = _fit_font(self.d, self.hook_screen, "Bold", 64, SAFE_RIGHT - LEFT, 2, 44)
            v = _text(vlines, vf, _rgba(b.accent), 1.05)
        else:
            v = _text([verb], _font("Bold", 64), _rgba(b.accent))
        out.append(Layer(v, (W - v.width) // 2, 772 + name.height, 0.45))
        if p.stage:
            stage = p.stage.replace("-", " ").replace("_", " ")
            stage = stage[:1].upper() + stage[1:]
            if not re.search(r"stage|startup|public|listed|enterprise", stage, re.I):
                stage += " stage"
            pill = _pill(stage, _font("SemiBold", 32), _rgba(b.ink), _rgba(self.card), 24, 12, _rgba(self.line))
            out.append(Layer(pill, (W - pill.width) // 2, 836 + name.height + v.height, 0.6))
        return out

    def _role(self, beat: Beat) -> list[Layer]:
        b, p = self.b, self.p
        out = self._context()
        font, lines = _fit_font(self.d, p.title, "Black", 104, SAFE_RIGHT - LEFT, 3, 64)
        title = _text(lines, font, _rgba(b.ink), 1.04)
        out.append(Layer(title, LEFT, 490, 0.05, 50))
        y = 490 + title.height + 56
        rows = []
        if p.location:
            rows.append(("WHERE", p.location, b.ink))
        if p.pay:
            rows.append(("PAY", p.pay, b.accent))
        if p.deadline or p.deadline_text:
            rows.append(("APPLY BY", p.deadline.strftime("%-d %b %Y") if p.deadline else p.deadline_text, b.ink))
        for i, (label, value, colour) in enumerate(rows[:3]):
            card = Image.new("RGBA", (SAFE_RIGHT - LEFT, 136), (0, 0, 0, 0))
            d = ImageDraw.Draw(card)
            d.rounded_rectangle((0, 0, card.width - 1, card.height - 1), 28, fill=_rgba(self.card),
                                outline=_rgba(self.line), width=2)
            d.text((36, 24), label, font=_font("Bold", 26), fill=_rgba(self.muted))
            vf = _font("Bold", 52)
            d.text((36, 58), _wrap(d, value, vf, card.width - 72, 1)[0], font=vf, fill=_rgba(colour))
            if y + card.height > 1160:
                break
            out.append(Layer(card, LEFT, y, 0.4 + 0.25 * i))
            y += 152
        return out

    def _about(self, beat: Beat) -> list[Layer]:
        b = self.b
        out = self._context()
        out.append(Layer(_text(["THE WORK"], _font("Bold", 30), _rgba(b.accent)), LEFT, 500, 0.0, 20))
        y = 560
        f = _font("SemiBold", 50)
        starts = self._sentence_starts(beat)
        room = 1150 - y
        lines_each = max(2, min(4, room // (len(beat.say) * 66) or 2))
        for s, at in zip(beat.say, starts):
            wrapped = _wrap(self.d, s, f, SAFE_RIGHT - LEFT - 48, lines_each)
            text = _text(wrapped, f, _rgba(b.ink), 1.14)
            item = Image.new("RGBA", (SAFE_RIGHT - LEFT, text.height + 8), (0, 0, 0, 0))
            ImageDraw.Draw(item).rounded_rectangle((0, 12, 10, 12 + min(text.height - 12, 120)), 5, fill=_rgba(b.accent))
            item.alpha_composite(text, (40, 0))
            if y + item.height > 1170:
                break
            out.append(Layer(item, LEFT, y, at))
            y += item.height + 40
        return out

    def _skills(self, beat: Beat) -> list[Layer]:
        b, p = self.b, self.p
        out = self._context()
        out.append(Layer(_text(["YOU'LL NEED"], _font("Bold", 30), _rgba(b.accent)), LEFT, 500, 0.0, 20))
        x, y = LEFT, 570
        f = _font("Bold", 50)
        times = {w.strip(",.").lower(): s for w, s, _ in beat.words}
        for i, s in enumerate(p.skills[:8]):
            chip = _pill(s, f, _rgba(b.ink), _rgba(self.card), 34, 20, _rgba(self.line))
            if x + chip.width > SAFE_RIGHT:
                x, y = LEFT, y + chip.height + 22
            if y + chip.height > 1170:
                break
            first = s.split()[0].strip(",.").lower()
            at = times.get(first, 0.3 + 0.2 * i)
            out.append(Layer(chip, x, y, min(at, beat.length - 0.5), 24))
            x += chip.width + 20
        return out

    def _apply(self, beat: Beat) -> list[Layer]:
        b, p = self.b, self.p
        out = self._context()
        out.append(Layer(_text(["HOW TO APPLY"], _font("Bold", 30), _rgba(b.accent)), LEFT, 500, 0.0, 20))
        size = 380
        if p.posting_url:
            import qrcode
            qr = qrcode.QRCode(border=0, error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10)
            qr.add_data(p.posting_url)
            qr.make(fit=True)
            code = qr.make_image(fill_color=b.base, back_color=(255, 255, 255)).convert("RGBA")
            code = code.resize((size - 56, size - 56), Image.NEAREST)
            tile = Image.new("RGBA", (size, size), (255, 255, 255, 255))
            tile.alpha_composite(code, (28, 28))
            tile, pad = _shadow(_round(tile, 36), 26, 150)
            out.append(Layer(tile, LEFT - pad, 560 - pad, 0.1, 50))
        right = LEFT + size + 44
        width = SAFE_RIGHT - right
        y = 572
        big = _text(_wrap(self.d, "Link in bio", _font("Black", 76), width, 2), _font("Black", 76), _rgba(b.accent), 1.0)
        out.append(Layer(big, right, y, 0.25))
        y += big.height + 18
        how = "or scan the code" if p.apply_method != "email" else "for the email address, or scan the code"
        f = _font("SemiBold", 40)
        block = _text(_wrap(self.d, how, f, width, 3), f, _rgba(self.muted), 1.1)
        out.append(Layer(block, right, y, 0.4))
        y += block.height + 30
        if p.deadline or p.deadline_text:
            when = p.deadline.strftime("%-d %b") if p.deadline else p.deadline_text
            pill = _pill(f"Closes {when}", _font("SemiBold", 32), _rgba(b.base), _rgba(b.accent), 22, 12)
            if pill.width > width:
                pill = _pill(_cut(self.d, f"Closes {when}", _font("SemiBold", 32), width - 44), _font("SemiBold", 32),
                             _rgba(b.base), _rgba(b.accent), 22, 12)
            out.append(Layer(pill, right, y, 0.5))
        if p.posting_url:
            link = _short_link(p.posting_url)
            size_ = 52
            while size_ > 30 and self.d.textlength(link, font=_font("Bold", size_)) > SAFE_RIGHT - LEFT - 64:
                size_ -= 2
            lf = _font("Bold", size_)
            text = _text([_wrap(self.d, link, lf, SAFE_RIGHT - LEFT - 64, 1)[0]], lf, _rgba(b.accent), 1.08)
            bar = Image.new("RGBA", (SAFE_RIGHT - LEFT, text.height + 60), (0, 0, 0, 0))
            ImageDraw.Draw(bar).rounded_rectangle((0, 0, bar.width - 1, bar.height - 1), 30, fill=_rgba(self.card),
                                                  outline=_rgba(b.accent), width=3)
            bar.alpha_composite(text, ((bar.width - text.width) // 2, 30))
            out.append(Layer(bar, LEFT, 990, 0.7))
        return out

    @staticmethod
    def _sentence_starts(beat: Beat) -> list[float]:
        starts, i = [], 0
        for s in beat.say:
            starts.append(max(0.0, beat.words[i][1] - 0.15) if i < len(beat.words) else 0.3)
            i += len(s.split())
        return starts

    # -- Chalk and his speech bubble

    def chalk(self, frame: Image.Image, pose: str, mouth: str, t: float, blink: bool) -> None:
        key = f"{pose}.{'blink' if blink and mouth == 'closed' else mouth}"
        sprite = self.sprites.get(key) or self.sprites["rest.closed"]
        x, y = self._chalk_xy()
        bob = int(round(7 * math.sin(2 * math.pi * t / 1.7)))
        frame.alpha_composite(sprite, (x, y + bob))

    def bubble(self, frame: Image.Image, beat: Beat, t: float) -> None:
        """The words being said, a few at a time, the current word in the accent colour."""
        spoken = [w for w in beat.words if w[1] <= t + 0.05]
        if not spoken or t > beat.words[-1][2] + 0.6:
            return
        # chunks of up to six words, each sentence starting a new chunk
        chunks, current, k = [], [], 0
        for s in beat.say:
            n = len(s.split())
            words = beat.words[k:k + n]
            k += n
            for w in words:
                current.append(w)
                if len(current) == 6:
                    chunks.append(current)
                    current = []
            if current:
                chunks.append(current)
                current = []
        chunk = next((c for c in chunks if c[0][1] <= t + 0.05 and t < c[-1][2] + 0.25), None)
        if chunk is None:
            chunk = [c for c in chunks if c[0][1] <= t + 0.05][-1]
        b = self.b
        x0, y0, x1 = 486, 1232, SAFE_RIGHT
        f = _font("Bold", 44)
        asc, desc = f.getmetrics()
        step = asc + desc + 8
        # lay the words out in lines
        lines, line, width = [], [], x1 - x0 - 72
        for w in chunk:
            trial = " ".join(v[0] for v in line + [w])
            if line and self.d.textlength(trial, font=f) > width:
                lines.append(line)
                line = [w]
            else:
                line.append(w)
        lines.append(line)
        lines = lines[:4]
        h = 56 + step * len(lines)
        d = ImageDraw.Draw(frame)
        d.rounded_rectangle((x0, y0, x1, y0 + h), 34, fill=_rgba(b.ink))
        d.polygon([(x0 + 2, y0 + 60), (x0 - 34, y0 + 92), (x0 + 2, y0 + 104)], fill=_rgba(b.ink))
        y = y0 + 28
        for ln in lines:
            x = x0 + 36
            for w in ln:
                active = w[1] <= t < w[2] + 0.04
                said = w[1] <= t
                colour = b.base if said else _mix(b.base, b.ink, 0.55)
                if active:
                    tw = self.d.textlength(w[0], font=f)
                    d.rounded_rectangle((x - 8, y - 2, x + tw + 8, y + asc + desc + 2), 12, fill=_rgba(b.accent))
                d.text((x, y), w[0], font=f, fill=_rgba(colour))
                x += self.d.textlength(w[0] + " ", font=f)
            y += step


def _ease(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return 1 - (1 - x) ** 3


def _with_alpha(im: Image.Image, a: float) -> Image.Image:
    if a >= 0.999:
        return im
    out = im.copy()
    out.putalpha(im.getchannel("A").point(lambda v: int(v * a)))
    return out


@dataclass
class Result:
    seconds: float
    width: int = W
    height: int = H
    beats: list[str] = field(default_factory=list)
    narration: list[str] = field(default_factory=list)
    script_by: str = "template"


def make(posting: dict[str, Any], options: dict[str, Any], voice, cache_dir: Path, out_mp4: Path, out_jpg: Path,
         posting_url: str = "", fetch: Callable[[str], Image.Image | None] = fetch_image,
         progress: Callable[[str], None] = lambda _: None, writer: Callable | None = None) -> Result:
    """Make the Short. `writer(posting, brand, target_seconds)` may return (beats, hook_screen) written by a
    model (shorts_writer.write); if it returns None, fails, or its lines do not fit, the template is used."""
    options = options if isinstance(options, dict) else {}
    language = options.get("language") or "en"
    if language != "en":
        raise ShortError("only English (`en`) is offered for now")
    aspect = options.get("aspect") or "9:16"
    if aspect != "9:16":
        raise ShortError("only the 9:16 aspect is offered for now")
    try:
        target = float(options.get("target_seconds") or 30)
    except (TypeError, ValueError):
        raise ShortError("`options.target_seconds` must be a number")
    target = min(MAX_SECONDS, max(MIN_SECONDS, target))
    p = Posting.read(posting, posting_url)
    brand = Brand.read(options.get("brand"))

    progress("fetching the logos")
    logo = fetch(p.logo_url) if p.logo_url else None
    brand_logo = fetch(brand.logo_url) if brand.logo_url else None

    progress("writing the script")
    written = None
    if writer is not None:
        try:
            written = writer(p, brand, target)
        except Exception as e:  # the template is always there
            print(f"shorts: the writer failed: {e}", flush=True)
    progress("speaking the lines")
    cache = Cache(Path(cache_dir))
    beats, hook_screen, script_by = plan(p, brand), "", "template"
    if written:
        try:
            _fit(written[0], target, voice, cache, language)
            beats, hook_screen, script_by = written[0], written[1], "claude"
        except ShortError as e:
            print(f"shorts: the written script does not fit ({e}); using the template", flush=True)
    if script_by == "template":
        _fit(beats, target, voice, cache, language)
    seconds = beats[-1].start + beats[-1].length
    track = _track(beats, seconds)
    frames = int(round(seconds * FPS))
    mouths = _mouths(track, frames)

    progress("drawing")
    comp = Composer(p, brand, logo, brand_logo, hook_screen)
    layers = {b.name: comp.layers(b) for b in beats}
    out_mp4 = Path(out_mp4)
    wav = out_mp4.with_suffix(".wav")
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((track * 32767).astype("<i2").tobytes())

    part = out_mp4.with_suffix(".part.mp4")
    ff = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
         "-r", str(FPS), "-i", "-", "-i", str(wav), "-map", "0:v", "-map", "1:a",
         "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-profile:v", "high", "-pix_fmt", "yuv420p",
         "-r", str(FPS), "-g", str(FPS * 2), "-c:a", "aac", "-b:a", "160k", "-ar", str(RATE), "-ac", "2",
         "-movflags", "+faststart", "-shortest", str(part)],
        stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    settled: dict[str, Image.Image] = {}
    try:
        for i in range(frames):
            t = i / FPS
            beat = next((b for b in reversed(beats) if b.start <= t), beats[0])
            bt = t - beat.start
            last = max(l.at for l in layers[beat.name]) + 0.4 if layers[beat.name] else 0
            if bt >= last and beat.name in settled:
                frame = settled[beat.name].copy()
            else:
                frame = comp.background.copy()
                for l in layers[beat.name]:
                    k = _ease((bt - l.at) / 0.4)
                    if k <= 0:
                        continue
                    frame.alpha_composite(_with_alpha(l.image, k), (l.x, l.y + int(l.rise * (1 - k))))
                if bt >= last:
                    settled[beat.name] = frame.copy()
            # fade the content out just before the next beat
            left = beat.length - bt
            if left < 0.18 and beat is not beats[-1]:
                frame = Image.blend(frame, comp.background, 1 - left / 0.18)
            blink = (t % 3.3) < 0.13
            comp.chalk(frame, beat.pose, mouths[i] if i < len(mouths) else "closed", t, blink)
            comp.bubble(frame, beat, bt)
            ff.stdin.write(frame.convert("RGB").tobytes())
            if i % (FPS * 5) == 0:
                progress(f"drawing: {int(100 * i / frames)}%")
        ff.stdin.close()
        err = ff.stderr.read().decode(errors="replace")
        if ff.wait() != 0:
            raise RuntimeError(f"ffmpeg failed: {err[-400:]}")
    finally:
        if ff.poll() is None:
            ff.kill()
        wav.unlink(missing_ok=True)
    part.replace(out_mp4)
    # The cover: the role, settled, with Chalk waving and no speech bubble.
    cover = (settled.get("role") or settled.get("hook") or comp.background).copy()
    comp.chalk(cover, "hello", "closed", 0.0, False)
    cover.convert("RGB").save(out_jpg, "JPEG", quality=88)
    return Result(seconds=round(frames / FPS, 2), beats=[b.name for b in beats],
                  narration=[s for b in beats for s in b.say], script_by=script_by)
