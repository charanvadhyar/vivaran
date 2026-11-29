"""The Shorts API: partner sites send a posting and get back a vertical video.

    POST /api/v1/videos               {posting_id, posting_url, posting, options, force?}
                                      -> 202 {id, state: "queued"}; the same posting_id again
                                         -> 200 with the video already made (unless force)
    GET  /api/v1/videos/{id}          -> the video
    GET  /api/v1/videos?posting_id=…  -> {"videos": [...]}, newest first
    GET  /media/shorts/{token}.mp4    -> the file, public, for Instagram and YouTube to fetch
    GET  /media/shorts/{token}.jpg    -> its cover

Every request carries `Authorization: Bearer <key>`. Keys are made on the admin page of the
site (tab "API"); only a hash is kept. A key may have a webhook: when a video is done or has
failed, the video object is POSTed there, signed with the key's webhook secret:

    X-Vivaran-Signature: sha256=<hex HMAC-SHA256 of the raw body>
    X-Vivaran-Event:     video.done | video.failed
    X-Vivaran-Delivery:  <video id>.<attempt>

The narration is written by Claude (shorts_writer.py) from the posting's facts, checked against
them, and ends on "link in bio"; if that fails the fixed template is used. The video object says
which (`script_by`: claude or template) and carries the `narration` text.

A webhook that fails is tried again after 30 s, 2 min and 10 min.

Videos are made one at a time by a worker thread; a video cut off by a restart is made again
(up to three tries). The narration uses the platform's voice key (GNANI_API_KEY), or no key at
all with CEVG_SHORTS_STANDIN=1 (a hum in place of a voice, for testing). Files are kept under
<CEVG_STORAGE>/shorts. SHORTS_MEDIA_URL, if set, is the public address the file links start
with (default: SITE_URL, which passes /media/* through to this server).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import traceback
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from psycopg.types.json import Jsonb

from . import providers, shorts, shorts_writer
from .voice import StandInVoice, _wav_bytes

MAX_BODY = 64 * 1024
RETRIES = (30, 120, 600)


class Babble(StandInVoice):
    """A stand-in voice for testing without a key: a quiet hum that rises and falls like
    syllables, as long as the sentence would take to say, so timing and the mouth can be seen."""

    def identity(self) -> str:
        return "babble|v1"

    def speak(self, text: str, language: str) -> bytes:
        import numpy as np
        n = int(max(0.8, len(text.split()) / 2.6) * self.RATE)
        t = np.arange(n) / self.RATE
        a = 0.2 * (0.5 + 0.5 * np.sin(2 * np.pi * 4.2 * t)) ** 2 * np.sin(2 * np.pi * 180 * t)
        return _wav_bytes((a * 32767).astype("<i2").tobytes(), self.RATE)


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class Shorts:
    def __init__(self, platform):
        self.platform = platform
        self.folder = platform.out_dir.parent / "shorts"
        self.folder.mkdir(parents=True, exist_ok=True)
        self.cache = platform.cache_dir / "shorts"
        self.media_url = (os.environ.get("SHORTS_MEDIA_URL") or platform.site_url).rstrip("/")
        self._keys: dict[str, tuple[float, dict[str, Any] | None]] = {}
        self._wake = threading.Event()
        self._recover()
        threading.Thread(target=self._work, name="shorts-worker", daemon=True).start()

    # -- keys ------------------------------------------------------------

    def key_for(self, token: str) -> dict[str, Any] | None:
        token = token.strip()
        if not token.startswith("viv_") or len(token) > 200:
            return None
        kept = self._keys.get(token)
        if kept and kept[0] > time.time():
            return kept[1]
        digest = hashlib.sha256(token.encode()).hexdigest()
        row = self.platform._one(
            "update api_keys set last_used_at = now() where key_hash = %s and revoked_at is null "
            "returning id, name, daily_limit, webhook_url", (digest,))
        self._keys[token] = (time.time() + 30, row)
        return row

    # -- the video object ------------------------------------------------

    def _public(self, row: dict[str, Any]) -> dict[str, Any]:
        done = row["state"] == "done"
        base = f"{self.media_url}/media/shorts/{row['media_token']}"
        return {
            "id": row["id"], "posting_id": row["posting_id"], "state": row["state"], "error": row["error"],
            "title": row["title"], "mp4_url": f"{base}.mp4" if done else None,
            "thumbnail_url": f"{base}.jpg" if done else None,
            "width": row["width"], "height": row["height"], "seconds": row["seconds"],
            "made": row["made"].isoformat() if row["made"] else None,
            "narration": row.get("narration"), "script_by": row.get("script_by"),
            "created": row["created_at"].isoformat() if row.get("created_at") else None,
        }

    _COLUMNS = ("v.id, v.posting_id, v.state, v.error, v.title, v.media_token, v.width, v.height, v.seconds, "
                "v.made, v.created_at, v.narration, v.script_by")

    # -- requests --------------------------------------------------------

    def create(self, key: dict[str, Any], body: Any) -> tuple[int, dict[str, Any]]:
        if not isinstance(body, dict):
            raise ApiError(400, "the body must be a JSON object")
        posting_id = shorts._clean(body.get("posting_id"), 200)
        if not posting_id:
            raise ApiError(400, "`posting_id` is required")
        posting_url = shorts._url(body.get("posting_url"))
        if body.get("posting_url") and not posting_url:
            raise ApiError(400, "`posting_url` must be an http(s) link")
        options = body.get("options") if isinstance(body.get("options"), dict) else {}
        try:  # check everything now, so a bad posting is a 400 and not a failed video later
            shorts.Posting.read(body.get("posting"), posting_url)
            shorts.Brand.read(options.get("brand"))
            if (options.get("aspect") or "9:16") != "9:16":
                raise shorts.ShortError("only the 9:16 aspect is offered for now")
            if (options.get("language") or "en") != "en":
                raise shorts.ShortError("only English (`en`) is offered for now")
            float(options.get("target_seconds") or 30)
        except shorts.ShortError as e:
            raise ApiError(400, str(e))
        except (TypeError, ValueError):
            raise ApiError(400, "`options.target_seconds` must be a number")
        voice = str(options.get("voice") or "default")
        if voice != "default":
            provider = providers.current()
            if provider.available():
                try:
                    provider.check(voice, "en")
                except Exception as e:
                    raise ApiError(400, f"`options.voice`: {e}")

        if not body.get("force"):
            existing = self.platform._one(
                f"select {self._COLUMNS} from short_videos v join api_keys k on k.id = v.key_id "
                "where k.name = %s and v.posting_id = %s and v.state <> 'failed' order by v.created_at desc limit 1",
                (key["name"], posting_id))
            if existing:
                return 200, self._public(existing)
        made_today = self.platform._one(
            "select count(*) as n from short_videos v join api_keys k on k.id = v.key_id "
            "where k.name = %s and v.created_at > now() - interval '1 day'", (key["name"],))["n"]
        if made_today >= key["daily_limit"]:
            raise ApiError(429, f"this key may make {key['daily_limit']} videos a day; try again tomorrow")

        video_id = "vid_" + secrets.token_hex(8)
        p = shorts.Posting.read(body.get("posting"), posting_url)
        title = f"{p.title} at {p.company}"[:200]
        row = self.platform._one(
            "insert into short_videos (id, key_id, posting_id, posting_url, request, title, media_token, "
            f"webhook_state) values (%s, %s, %s, %s, %s, %s, %s, %s) returning {self._COLUMNS.replace('v.', '')}",
            (video_id, key["id"], posting_id, posting_url or None,
             Jsonb({"posting": body.get("posting"), "options": options, "posting_url": posting_url}),
             title, secrets.token_urlsafe(24), "pending" if key.get("webhook_url") else None))
        self._wake.set()
        return 202, {"id": row["id"], "state": "queued"}

    def get(self, key: dict[str, Any], video_id: str) -> dict[str, Any]:
        row = self.platform._one(
            f"select {self._COLUMNS} from short_videos v join api_keys k on k.id = v.key_id "
            "where k.name = %s and v.id = %s", (key["name"], video_id))
        if not row:
            raise ApiError(404, "no such video")
        return self._public(row)

    def list(self, key: dict[str, Any], posting_id: str | None) -> dict[str, Any]:
        if posting_id:
            rows = self.platform._all(
                f"select {self._COLUMNS} from short_videos v join api_keys k on k.id = v.key_id "
                "where k.name = %s and v.posting_id = %s order by v.created_at desc limit 50",
                (key["name"], posting_id))
        else:
            rows = self.platform._all(
                f"select {self._COLUMNS} from short_videos v join api_keys k on k.id = v.key_id "
                "where k.name = %s order by v.created_at desc limit 50", (key["name"],))
        return {"videos": [self._public(r) for r in rows]}

    def media(self, name: str) -> Path | None:
        token, dot, ext = name.rpartition(".")
        if not dot or ext not in ("mp4", "jpg") or not token or len(token) > 64:
            return None
        row = self.platform._one("select id from short_videos where media_token = %s and state = 'done'", (token,))
        if not row:
            return None
        path = self.folder / f"{row['id']}.{ext}"
        return path if path.is_file() else None

    # -- the worker ------------------------------------------------------

    def _recover(self) -> None:
        """A video cut off by a restart goes back in the queue, up to three tries."""
        self.platform._execute(
            "update short_videos set state = 'failed', error = 'the server restarted three times while making "
            "this video', made = now() where state = 'running' and attempts >= 3")
        self.platform._execute("update short_videos set state = 'queued' where state = 'running'")
        for row in self.platform._all("select id from short_videos where webhook_state = 'pending' "
                                      "and state in ('done', 'failed')"):
            threading.Thread(target=self._announce, args=(row["id"],), daemon=True).start()

    def _next(self) -> dict[str, Any] | None:
        with self.platform._connect() as db:
            return db.execute(
                "update short_videos set state = 'running', attempts = attempts + 1 where id = ("
                "select id from short_videos where state = 'queued' order by created_at "
                "for update skip locked limit 1) returning id, request").fetchone()

    def _work(self) -> None:
        while True:
            try:
                job = self._next()
            except Exception as e:
                print(f"shorts: could not read the queue: {e}", flush=True)
                job = None
                time.sleep(10)
            if job is None:
                self._wake.wait(15)
                self._wake.clear()
                continue
            self._make(job["id"], job["request"])

    def _voice(self, options: dict[str, Any]):
        if os.environ.get("CEVG_SHORTS_STANDIN") == "1":
            return Babble()
        provider = providers.current()
        if not provider.available():
            raise RuntimeError("this server has no voice key (GNANI_API_KEY), so it cannot narrate")
        speaker = options.get("voice")
        speaker = None if not speaker or speaker == "default" else str(speaker)
        provider.check(speaker, "en")
        return provider.voice(speaker or provider.default_speaker("en"), 1.0)

    def _make(self, video_id: str, request: dict[str, Any]) -> None:
        mp4, jpg = self.folder / f"{video_id}.mp4", self.folder / f"{video_id}.jpg"
        try:
            options = request.get("options") or {}
            result = shorts.make(request.get("posting"), options, self._voice(options), self.cache, mp4, jpg,
                                 posting_url=request.get("posting_url") or "",
                                 writer=lambda p, b, t: shorts_writer.write(p, b, t, log=lambda m: print(m, flush=True)))
            self.platform._execute(
                "update short_videos set state = 'done', error = null, width = %s, height = %s, seconds = %s, "
                "script_by = %s, narration = %s, made = now() where id = %s",
                (result.width, result.height, result.seconds, result.script_by, " ".join(result.narration), video_id))
            print(f"shorts: {video_id} done, {result.seconds} s, script by {result.script_by}", flush=True)
        except Exception as e:
            reason = str(e) if isinstance(e, (shorts.ShortError, providers.VoiceError, RuntimeError)) else \
                "something went wrong while making the video"
            print(f"shorts: {video_id} failed: {e}\n{traceback.format_exc()}", flush=True)
            self.platform._execute("update short_videos set state = 'failed', error = %s, made = now() where id = %s",
                                   (reason[:500], video_id))
        threading.Thread(target=self._announce, args=(video_id,), daemon=True).start()

    # -- the webhook -----------------------------------------------------

    def _secret(self, key_id: int) -> bytes | None:
        passphrase = os.environ.get("CEVG_KEY_SECRET", "").strip()
        if not passphrase:
            return None
        row = self.platform._one("select pgp_sym_decrypt(webhook_secret_enc, %s) as s from api_keys "
                                 "where id = %s and webhook_secret_enc is not null", (passphrase, key_id))
        value = (row or {}).get("s")
        if isinstance(value, (bytes, bytearray, memoryview)):
            value = bytes(value).decode()
        return value.encode() if value else None

    def _announce(self, video_id: str) -> None:
        for attempt, wait in enumerate((0,) + RETRIES, start=1):
            time.sleep(wait)
            row = self.platform._one(
                f"select {self._COLUMNS}, v.key_id, v.webhook_state, k.webhook_url from short_videos v "
                "join api_keys k on k.id = v.key_id where v.id = %s", (video_id,))
            if not row or row["webhook_state"] != "pending" or not row["webhook_url"]:
                return
            body = json.dumps(self._public(row), separators=(",", ":")).encode()
            secret = self._secret(row["key_id"])
            headers = {"Content-Type": "application/json", "User-Agent": "Vivaran-Webhook/1",
                       "X-Vivaran-Event": f"video.{row['state']}", "X-Vivaran-Delivery": f"{video_id}.{attempt}"}
            if secret:
                headers["X-Vivaran-Signature"] = "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()
            ok = False
            try:
                _check_webhook(row["webhook_url"])
                req = urllib.request.Request(row["webhook_url"], data=body, headers=headers, method="POST")
                with urllib.request.urlopen(req, timeout=15) as r:
                    ok = 200 <= r.status < 300
            except Exception as e:
                print(f"shorts: webhook for {video_id}, try {attempt}: {e}", flush=True)
            self.platform._execute("update short_videos set webhook_tries = webhook_tries + 1, webhook_state = %s "
                                   "where id = %s", ("sent" if ok else "pending" if attempt <= len(RETRIES)
                                                     else "failed", video_id))
            if ok:
                return


def _check_webhook(url: str) -> None:
    p = urllib.parse.urlsplit(url)
    local = p.hostname in ("localhost", "127.0.0.1") and os.environ.get("CEVG_SHORTS_LOCAL_WEBHOOK") == "1"
    if p.scheme != "https" and not local:
        raise ValueError("webhooks go to https addresses only")
    if not local:
        shorts._public(url)


# ---------------------------------------------------------------- HTTP

async def handle(service: Shorts, scope, receive, send, parts: list[str]) -> None:
    """/api/v1/videos[/<id>] and /media/shorts/<file>, from the gate in hosted.py."""
    import anyio
    from starlette.requests import Request
    from starlette.responses import FileResponse, JSONResponse

    async def answer(status: int, data: dict[str, Any]) -> None:
        headers = {"cache-control": "no-store"}
        if status == 401:
            headers["www-authenticate"] = 'Bearer realm="vivaran-api"'
        await JSONResponse(data, status_code=status, headers=headers)(scope, receive, send)

    method = scope["method"]
    if parts[0] == "media":
        if len(parts) != 3 or parts[1] != "shorts" or method not in ("GET", "HEAD"):
            return await answer(404, {"error": "not found"})
        path = await anyio.to_thread.run_sync(service.media, parts[2])
        if path is None:
            return await answer(404, {"error": "not found"})
        kind = "video/mp4" if path.suffix == ".mp4" else "image/jpeg"
        return await FileResponse(path, media_type=kind, headers={"cache-control": "public, max-age=86400"})(
            scope, receive, send)

    # /api/v1/videos, /api/v1/videos/<id>
    if parts[:3] != ["api", "v1", "videos"] or len(parts) > 4:
        return await answer(404, {"error": "not found"})
    auth = dict(scope["headers"]).get(b"authorization", b"").decode("latin-1")
    kind, _, token = auth.partition(" ")
    if kind.lower() != "bearer" or not token.strip():
        return await answer(401, {"error": "send the API key as `Authorization: Bearer <key>`"})
    key = await anyio.to_thread.run_sync(service.key_for, token)
    if key is None:
        return await answer(401, {"error": "this API key is not valid or has been revoked"})
    request = Request(scope, receive)
    try:
        if len(parts) == 4:
            if method != "GET":
                return await answer(405, {"error": "use GET"})
            return await answer(200, await anyio.to_thread.run_sync(service.get, key, parts[3]))
        if method == "GET":
            posting_id = request.query_params.get("posting_id")
            return await answer(200, await anyio.to_thread.run_sync(service.list, key, posting_id))
        if method != "POST":
            return await answer(405, {"error": "use GET or POST"})
        raw = b""
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > MAX_BODY:
                return await answer(413, {"error": "the body is larger than 64 KB"})
        try:
            body = json.loads(raw or b"null")
        except ValueError:
            return await answer(400, {"error": "the body must be JSON"})
        status, data = await anyio.to_thread.run_sync(service.create, key, body)
        return await answer(status, data)
    except ApiError as e:
        return await answer(e.status, {"error": str(e)})
    except Exception as e:
        print(f"shorts api: {e}\n{traceback.format_exc()}", flush=True)
        return await answer(500, {"error": "something went wrong on Vivaran's side"})
