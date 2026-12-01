"""A small client for Muse Ember on the Meta Model API.

Every call goes through `chat()`, which:
  * refuses to run once an optional spending cap is reached,
  * logs the prompt, the response and the token usage to data/trace.jsonl,
  * works out the cost from Meta's list price.

That trace file is the "prompt/token trace" the hackathon asks for.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from . import config

_lock = threading.Lock()


class EmberError(RuntimeError):
    pass


class BudgetExceeded(EmberError):
    pass


def dry_trace_path() -> Path:
    """Dry-run calls are logged here, apart from the real trace."""
    return config.DATA_DIR / "trace-dryrun.jsonl"


def trace_path() -> Path:
    return config.DATA_DIR / "trace.jsonl"


def cost_usd(usage: dict) -> float:
    prompt = int(usage.get("prompt_tokens") or 0)
    completion = int(usage.get("completion_tokens") or 0)
    cached = int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
    tier = config.PRICE["long" if prompt > config.LONG_CONTEXT_THRESHOLD else "standard"]
    fresh = max(prompt - cached, 0)
    return (fresh * tier["input"] + cached * tier["cached"] + completion * tier["output"]) / 1_000_000


def read_trace() -> list[dict]:
    path = trace_path()
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def spent_usd() -> float:
    return sum(float(r.get("cost_usd") or 0) for r in read_trace())


def summary() -> dict:
    rows = read_trace()
    by_purpose: dict[str, dict] = {}
    totals = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0,
              "reasoning_tokens": 0, "cost_usd": 0.0}
    for r in rows:
        u = r.get("usage") or {}
        p = by_purpose.setdefault(r.get("purpose", "other"), {"calls": 0, "cost_usd": 0.0, "tokens": 0})
        p["calls"] += 1
        p["cost_usd"] += float(r.get("cost_usd") or 0)
        p["tokens"] += int(u.get("total_tokens") or 0)
        totals["calls"] += 1
        totals["prompt_tokens"] += int(u.get("prompt_tokens") or 0)
        totals["completion_tokens"] += int(u.get("completion_tokens") or 0)
        totals["reasoning_tokens"] += int((u.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0)
        totals["cost_usd"] += float(r.get("cost_usd") or 0)
    return {
        "model": config.MODEL,
        "budget_usd": config.BUDGET_USD,
        "remaining_usd": (max(config.BUDGET_USD - totals["cost_usd"], 0.0)
                          if config.BUDGET_USD else None),
        "totals": totals,
        "by_purpose": by_purpose,
        "key_configured": bool(config.API_KEY),
        "dry_run": config.DRY_RUN,
    }


def _redact_images(messages: list[dict]) -> list[dict]:
    """Keep the trace readable: swap base64 image, audio and video data for a hash and size."""
    out = []
    for m in messages:
        content = m.get("content")
        if isinstance(content, list):
            parts = []
            for part in content:
                kind = part.get("type")
                if kind in ("image_url", "video_url"):
                    url = (part.get(kind) or {}).get("url", "")
                    digest = hashlib.sha256(url.encode()).hexdigest()[:16]
                    label = "image" if kind == "image_url" else "video"
                    parts.append({"type": kind, kind: f"[{label} sha256:{digest} {len(url)} chars]"})
                elif kind == "input_audio":
                    a = part.get("input_audio") or {}
                    data = a.get("data", "")
                    digest = hashlib.sha256(data.encode()).hexdigest()[:16]
                    parts.append({"type": kind, kind: f"[audio {a.get('format')} sha256:{digest} {len(data)} chars]"})
                else:
                    parts.append(part)
            m = {**m, "content": parts}
        out.append(m)
    return out


def _log(record: dict) -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    with _lock, trace_path().open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def _post(path: str, payload: dict) -> dict:
    req = urllib.request.Request(
        config.BASE_URL + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {config.API_KEY}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=config.TIMEOUT_S) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:800]
        raise EmberError(f"Meta Model API returned HTTP {e.code}: {body}") from None
    except urllib.error.URLError as e:
        raise EmberError(f"Could not reach the Meta Model API: {e.reason}") from None


def chat(messages: list[dict], *, purpose: str, effort: str = "low",
         tools: list[dict] | None = None, response_format: dict | None = None,
         max_tokens: int | None = None) -> dict:
    """One Chat Completions call to Muse Ember. Returns the assistant message."""
    if config.DRY_RUN:
        from . import dryrun
        message = dryrun.respond(messages, purpose, tools, response_format)
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        with _lock, dry_trace_path().open("a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "dry_run": True, "purpose": purpose, "messages": _redact_images(messages),
                "tools": [t["function"]["name"] for t in (tools or [])],
                "response": {"content": message.get("content"), "tool_calls": message.get("tool_calls")},
                "usage": {}, "cost_usd": 0.0,
            }, ensure_ascii=False) + "\n")
        return message
    if not config.API_KEY:
        raise EmberError("MODEL_API_KEY is not set. Add it to .env (see README).")
    if config.BUDGET_USD and spent_usd() >= config.BUDGET_USD:
        raise BudgetExceeded(
            f"Spending cap of ${config.BUDGET_USD:.2f} reached. Raise or remove EMBER_BUDGET_USD to continue."
        )

    payload: dict[str, Any] = {
        "model": config.MODEL,
        "messages": messages,
        "reasoning_effort": effort,
    }
    if tools:
        payload["tools"] = tools
    if response_format:
        payload["response_format"] = response_format
    if max_tokens:
        payload["max_tokens"] = max_tokens

    started = time.time()
    try:
        data = _post("/chat/completions", payload)
    except EmberError as e:
        _log({
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "purpose": purpose, "model": config.MODEL, "reasoning_effort": effort,
            "error": str(e), "messages": _redact_images(messages),
            "usage": {}, "cost_usd": 0.0,
        })
        raise

    usage = data.get("usage") or {}
    cost = cost_usd(usage)
    choice = (data.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    _log({
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "purpose": purpose,
        "id": data.get("id"),
        "model": data.get("model", config.MODEL),
        "reasoning_effort": effort,
        "latency_s": round(time.time() - started, 2),
        "messages": _redact_images(messages),
        "tools": [t["function"]["name"] for t in (tools or [])],
        "response": {
            "content": message.get("content"),
            "tool_calls": message.get("tool_calls"),
            "finish_reason": choice.get("finish_reason"),
        },
        "usage": usage,
        "cost_usd": round(cost, 8),
    })
    return message


def parse_json(text: str | None) -> dict:
    """Pull a JSON object out of a model reply, tolerating code fences."""
    if not text:
        raise EmberError("Ember returned an empty reply.")
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`")
        if t.lower().startswith("json"):
            t = t[4:]
    start, end = t.find("{"), t.rfind("}")
    if start == -1 or end == -1:
        raise EmberError("Ember's reply was not JSON.")
    return json.loads(t[start:end + 1])
