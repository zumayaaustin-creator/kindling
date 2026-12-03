"""HTTP server: a JSON API plus the single-page app in /static.

Standard library only, so `python3 -m kindling` is all it takes to run.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import mimetypes
import re
import socket
import sys
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import agents, archive, config, ember

STATIC = config.ROOT / "static"
MAX_BODY = 64 * 1024 * 1024
MAX_IMAGES = 6
MAX_AUDIO = 3
MAX_VIDEO = 2
# What Meta documents for Ember media input: JPEG/PNG/WebP images, MP4 video,
# WAV/MP3 audio. The browser converts other formats before upload.
MEDIA_TYPES = {
    "image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp",
    "audio/wav": ".wav", "audio/mpeg": ".mp3", "video/mp4": ".mp4",
}
DATA_URL = re.compile(r"^data:([a-z]+/[a-z0-9.+-]+);base64,([A-Za-z0-9+/=\s]+)$")
UPLOAD_NAME = re.compile(r"[0-9a-f]{24}\.(jpg|png|webp|wav|mp3|mp4)")


def uploads_dir() -> Path:
    d = config.DATA_DIR / "uploads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_media(data_url: str, allowed_prefix: str) -> str:
    """Store one uploaded file; returns its file name under data/uploads."""
    m = DATA_URL.match(data_url or "")
    if not m or m.group(1) not in MEDIA_TYPES or not m.group(1).startswith(allowed_prefix):
        kinds = ", ".join(k for k in MEDIA_TYPES if k.startswith(allowed_prefix))
        raise ValueError(f"Unsupported file. Accepted here: {kinds}.")
    try:
        raw = base64.b64decode(m.group(2), validate=False)
    except binascii.Error:
        raise ValueError("File data is not valid base64.") from None
    name = hashlib.sha256(raw).hexdigest()[:24] + MEDIA_TYPES[m.group(1)]
    (uploads_dir() / name).write_bytes(raw)
    return name


class Handler(BaseHTTPRequestHandler):
    server_version = "Kindling/0.1"

    def log_message(self, fmt, *args):  # quieter console
        if not self.path.startswith("/static"):
            super().log_message(fmt, *args)

    # ---------- helpers
    def _json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status, message):
        self._json({"error": message}, status)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise ValueError("Upload is too large (25 MB max).")
        raw = self.rfile.read(length) if length else b"{}"
        return json.loads(raw.decode("utf-8") or "{}")

    def _file(self, path: Path):
        if not path.is_file():
            return self._error(404, "Not found")
        data = path.read_bytes()
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # ---------- routes
    def do_GET(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if url.path in ("/", "/index.html"):
                return self._file(STATIC / "index.html")
            if url.path.startswith("/static/"):
                target = (STATIC / url.path[len("/static/"):]).resolve()
                if STATIC.resolve() not in target.parents:
                    return self._error(404, "Not found")
                return self._file(target)
            if url.path.startswith("/uploads/"):
                name = url.path[len("/uploads/"):]
                if not UPLOAD_NAME.fullmatch(name):
                    return self._error(404, "Not found")
                return self._file(uploads_dir() / name)
            if url.path in ("/health", "/api/health"):
                return self._json({"status": "ok", "app": "kindling"})
            if url.path == "/api/status":
                return self._json({"stats": archive.stats(), "trace": ember.summary(),
                                   "kinds": archive.KINDS})
            if url.path == "/api/entries":
                pid = int(q["person"]) if q.get("person", "").isdigit() else None
                limit = min(int(q["limit"]), 1000) if q.get("limit", "").isdigit() else 50
                return self._json(archive.search(q.get("q", ""), q.get("kind", ""), pid, limit=limit))
            m = re.fullmatch(r"/api/entries/(\d+)", url.path)
            if m:
                e = archive.get_entry(int(m.group(1)))
                return self._json(e) if e else self._error(404, "No such entry")
            if url.path == "/api/people":
                return self._json(archive.list_people())
            if url.path == "/api/trace":
                return self._json({"summary": ember.summary(), "calls": ember.read_trace()[-200:]})
            if url.path == "/api/trace.jsonl":
                path = ember.trace_path()
                data = path.read_bytes() if path.exists() else b""
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.send_header("Content-Disposition", "attachment; filename=ember-trace.jsonl")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            return self._error(404, "Not found")
        except Exception as e:  # keep the server up
            traceback.print_exc()
            return self._error(500, str(e))

    def do_POST(self):
        url = urlparse(self.path)
        try:
            body = self._body()
            if url.path == "/api/entries":
                text = str(body.get("text") or "")[:20000]
                images = list(body.get("images") or [])[:MAX_IMAGES]
                audio = list(body.get("audio") or [])[:MAX_AUDIO]
                video = list(body.get("video") or [])[:MAX_VIDEO]
                told_by = str(body.get("told_by") or "")
                if not text.strip() and not (images or audio or video):
                    return self._error(400, "Add some words, a photo, a recording or a video.")
                names = ([save_media(u, "image/") for u in images]
                         + [save_media(u, "audio/") for u in audio]
                         + [save_media(u, "video/") for u in video])
                structured = agents.structure_entry(text, images, told_by, audio=audio, video=video)
                entry_id = archive.add_entry(structured=structured, original_text=text,
                                             told_by=told_by, images=names)
                return self._json(archive.get_entry(entry_id), 201)
            m = re.fullmatch(r"/api/entries/(\d+)/answer", url.path)
            if m:
                entry_id = int(m.group(1))
                if not archive.get_entry(entry_id):
                    return self._error(404, "No such entry")
                question = str(body.get("question") or "").strip()[:500]
                typed = str(body.get("text") or "").strip()[:20000]
                clip = str(body.get("audio") or "")
                if not question or not (typed or clip):
                    return self._error(400, "Send the question and a recorded or typed answer.")
                media = [save_media(clip, "audio/")] if clip else []
                answer = typed or agents.transcribe_answer(clip, question)
                if not answer:
                    answer = "[No words could be made out. The recording is kept with this memory.]"
                return self._json(archive.append_answer(entry_id, question, answer, media))
            m = re.fullmatch(r"/api/entries/(\d+)/voice", url.path)
            if m:
                # "Lend your voice": a family member reads a memory aloud. The words are
                # already in the archive, so this is stored as-is with no Ember call.
                entry_id = int(m.group(1))
                if not archive.get_entry(entry_id):
                    return self._error(404, "No such entry")
                clip = str(body.get("audio") or "")
                if not clip:
                    return self._error(400, "Send the recording.")
                name = save_media(clip, "audio/")
                return self._json(archive.attach_voice(entry_id, name, str(body.get("read_by") or "")))
            if url.path == "/api/transcribe":
                clip = str(body.get("audio") or "")
                m = DATA_URL.match(clip)
                if not m or m.group(1) not in ("audio/wav", "audio/mpeg"):
                    return self._error(400, "Recording must be WAV or MP3.")
                return self._json({"text": agents.transcribe_question(clip)})
            if url.path == "/api/ask":
                question = str(body.get("question") or "").strip()[:1000]
                if not question:
                    return self._error(400, "Ask a question.")
                return self._json(agents.ask(question))
            return self._error(404, "Not found")
        except ember.BudgetExceeded as e:
            return self._error(HTTPStatus.PAYMENT_REQUIRED, str(e))
        except ember.EmberError as e:
            return self._error(502, str(e))
        except (ValueError, json.JSONDecodeError) as e:
            return self._error(400, str(e))
        except Exception as e:
            traceback.print_exc()
            return self._error(500, str(e))

    def do_DELETE(self):
        path = urlparse(self.path).path
        m = re.fullmatch(r"/api/entries/(\d+)/media/([0-9a-f]{24}\.(?:wav|mp3))", path)
        if m:
            # Remove one recording from a memory, e.g. to record it again. No Ember call.
            entry_id, name = int(m.group(1)), m.group(2)
            updated = archive.remove_media(entry_id, name)
            if not updated:
                return self._error(404, "That recording isn't on this memory.")
            if not archive.media_in_use(name):
                (uploads_dir() / name).unlink(missing_ok=True)
            return self._json(updated)
        m = re.fullmatch(r"/api/entries/(\d+)", path)
        if not m:
            return self._error(404, "Not found")
        ok = archive.delete_entry(int(m.group(1)))
        return self._json({"deleted": ok}, 200 if ok else 404)


class KindlingServer(ThreadingHTTPServer):
    """An HTTP server that refuses to share its port.

    Python's default turns on address reuse. On Windows that lets a second
    program bind a port that is already in use, so the browser can end up
    talking to the other program. Here the bind is exclusive everywhere.
    """
    allow_reuse_address = sys.platform != "win32"  # SO_REUSEADDR is safe on Linux/macOS
    daemon_threads = True

    def server_bind(self):
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def port_in_use(host: str, port: int) -> bool:
    """True if something already answers on host:port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def make_server(host: str | None = None, port: int | None = None) -> ThreadingHTTPServer:
    return KindlingServer((host or config.HOST, config.PORT if port is None else port), Handler)


def bind_server() -> ThreadingHTTPServer:
    """Bind the configured port, or the next free one if the user didn't pick one."""
    host = config.HOST
    candidates = [config.PORT] if config.PORT_SET else list(range(config.PORT, config.PORT + 10))
    busy = []
    for port in candidates:
        if port_in_use(host, port):
            busy.append(port)
            continue
        try:
            return make_server(host, port)
        except OSError:
            busy.append(port)
    ports = ", ".join(str(p) for p in busy)
    hint = (f"Another program is already using port {ports}. Pick a free one by adding a line like "
            f"KINDLING_PORT={busy[-1] + 100} to your settings file, then start Kindling again.")
    raise SystemExit(f"Kindling could not start. {hint}")


def main():
    srv = bind_server()
    host, port = srv.server_address[:2]
    url = f"http://{host}:{port}"
    if port != config.PORT:
        print(f"Port {config.PORT} was busy, so Kindling is using port {port} instead.")
    print("")
    print(f"  Kindling is running. Open this address in your browser:  {url}")
    print("")
    cap = f"spending cap: ${config.BUDGET_USD:.2f}" if config.BUDGET_USD else "no spending cap"
    print(f"Model: {config.MODEL}  ·  {cap}  ·  data: {config.DATA_DIR}")
    if config.DRY_RUN:
        print("DRY RUN: no Ember calls will be made. AI replies are placeholders and cost $0.")
    elif not config.API_KEY:
        print("Warning: MODEL_API_KEY is not set. Copy .env.example to .env and add your key.")
    print("Press Ctrl+C to stop.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
