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
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import agents, archive, config, ember

STATIC = config.ROOT / "static"
MAX_BODY = 25 * 1024 * 1024
MAX_IMAGES = 6
DATA_URL = re.compile(r"^data:(image/(?:jpeg|png|webp));base64,([A-Za-z0-9+/=\s]+)$")


def uploads_dir() -> Path:
    d = config.DATA_DIR / "uploads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_image(data_url: str) -> str:
    m = DATA_URL.match(data_url)
    if not m:
        raise ValueError("Images must be JPEG, PNG or WebP data URLs.")
    try:
        raw = base64.b64decode(m.group(2), validate=False)
    except binascii.Error:
        raise ValueError("Image data is not valid base64.") from None
    ext = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}[m.group(1)]
    name = hashlib.sha256(raw).hexdigest()[:24] + ext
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
                if not re.fullmatch(r"[0-9a-f]{24}\.(jpg|png|webp)", name):
                    return self._error(404, "Not found")
                return self._file(uploads_dir() / name)
            if url.path == "/api/status":
                return self._json({"stats": archive.stats(), "trace": ember.summary(),
                                   "kinds": archive.KINDS})
            if url.path == "/api/entries":
                pid = int(q["person"]) if q.get("person", "").isdigit() else None
                return self._json(archive.search(q.get("q", ""), q.get("kind", ""), pid))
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
                told_by = str(body.get("told_by") or "")
                if not text.strip() and not images:
                    return self._error(400, "Add some words or at least one photo.")
                names = [save_image(u) for u in images]
                structured = agents.structure_entry(text, images, told_by)
                entry_id = archive.add_entry(structured=structured, original_text=text,
                                             told_by=told_by, images=names)
                return self._json(archive.get_entry(entry_id), 201)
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
        m = re.fullmatch(r"/api/entries/(\d+)", urlparse(self.path).path)
        if not m:
            return self._error(404, "Not found")
        ok = archive.delete_entry(int(m.group(1)))
        return self._json({"deleted": ok}, 200 if ok else 404)


def make_server(host: str | None = None, port: int | None = None) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host or config.HOST, config.PORT if port is None else port), Handler)


def main():
    srv = make_server()
    host, port = srv.server_address[:2]
    print(f"Kindling is running at http://{host}:{port}")
    print(f"Model: {config.MODEL}  ·  app budget: ${config.BUDGET_USD:.2f}  ·  data: {config.DATA_DIR}")
    if not config.API_KEY:
        print("Warning: MODEL_API_KEY is not set. Copy .env.example to .env and add your key.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
