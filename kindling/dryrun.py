"""Dry run: stand-in replies so the whole app can be tested for $0.

Turned on with KINDLING_DRY_RUN=1. Nothing is sent to the Meta Model API.
Uploads, recordings, the database and search all run for real; only the
model's replies are placeholders, and every one says "[Dry run]" so it can't
be mistaken for Ember's work. The replies have the same shape as Ember's, so
a parsing or display bug shows up here without spending credits.
"""
from __future__ import annotations

import json
import re

FAMILY = r"(?:Grandma|Grandpa|Grandmother|Grandfather|Great-grandma|Great-grandpa|Aunt|Uncle|Mom|Dad|Cousin)"
RELATION = {"grandma": "grandmother", "grandmother": "grandmother", "grandpa": "grandfather",
            "grandfather": "grandfather", "great-grandma": "great-grandmother",
            "great-grandpa": "great-grandfather", "aunt": "aunt", "uncle": "uncle",
            "mom": "mother", "dad": "father", "cousin": "cousin"}
STOP = set("""the and for with that this from have were was when what then they them their
there would could about into your our his her she him has had are you all but not one
out who how its it's""".split())


def _parts(messages: list[dict]) -> list[dict]:
    content = messages[-1].get("content")
    return content if isinstance(content, list) else [{"type": "text", "text": content or ""}]


def _text(messages: list[dict]) -> str:
    return " ".join(p.get("text", "") for p in _parts(messages) if p.get("type") == "text")


def _structure(messages: list[dict]) -> str:
    parts = _parts(messages)
    intro = _text(messages)
    m = re.search(r'"""\n(.*)\n"""', intro, re.S)
    words = m.group(1).strip() if m else ""
    n_img = sum(p.get("type") == "image_url" for p in parts)
    n_aud = sum(p.get("type") == "input_audio" for p in parts)
    n_vid = sum(p.get("type") == "video_url" for p in parts)

    people = []
    for rel, name in re.findall(rf"\b({FAMILY})\s+([A-Z][a-z]+)", words):
        full = f"{rel} {name}"
        if all(p["name"] != full for p in people):
            people.append({"name": full, "relation": RELATION.get(rel.lower(), "")})
    years = re.findall(r"\b(1[89]\d\d|20[0-2]\d)(?:s|\b)", words)
    era = f"{years[0][:3]}0s" if years else ""
    counts: dict[str, int] = {}
    for w in re.findall(r"[a-z']{4,}", words.lower()):
        if w not in STOP:
            counts[w] = counts.get(w, 0) + 1
    tags = [w for w, _ in sorted(counts.items(), key=lambda kv: -kv[1])[:4]] or ["memory"]

    attached = []
    if n_img:
        attached.append(f"{n_img} photo(s)")
    if n_aud:
        attached.append(f"{n_aud} recording(s)")
    if n_vid:
        attached.append(f"{n_vid} video(s)")
    transcription = "\n".join(
        [f"[Dry run] Photo {i + 1}: Ember would transcribe the handwriting here." for i in range(n_img)]
        + [f"[Dry run] Recording {i + 1}: Ember would write down what was said here." for i in range(n_aud)]
        + [f"[Dry run] Video {i + 1}: Ember would write down the speech here." for i in range(n_vid)])
    first = " ".join(words.split()[:6]) if words else ""
    return json.dumps({
        "title": f"[Dry run] {first}" if first else "[Dry run] New memory",
        "kind": "story",
        "summary": ("[Dry run] Placeholder summary. " + (words[:140] if words else
                    f"A memory with {', '.join(attached) or 'no words'} attached.")).strip(),
        "era": era,
        "people": people,
        "places": [],
        "tags": tags,
        "transcription": transcription,
        "follow_up_questions": [
            "[Dry run] Who first taught this to the family?",
            "[Dry run] When and where did this usually happen?",
            "[Dry run] What detail would be lost if nobody wrote it down?",
        ],
    })


def _ask(messages: list[dict], tools: list[dict] | None) -> dict:
    tool_msgs = [m for m in messages if m.get("role") == "tool"]
    if tools and not tool_msgs:
        first_user = next(m for m in messages if m.get("role") == "user")
        ids = re.findall(r'"id": (\d+)', first_user.get("content") or "")
        call = ({"name": "read_entry", "arguments": json.dumps({"id": int(ids[0])})} if ids
                else {"name": "search_archive", "arguments": json.dumps({"query": "family"})})
        return {"role": "assistant", "content": "",
                "tool_calls": [{"id": "dryrun_call_1", "type": "function", "function": call}]}
    for m in reversed(tool_msgs):
        try:
            data = json.loads(m.get("content") or "null")
        except json.JSONDecodeError:
            continue
        hit = data[0] if isinstance(data, list) and data else data
        if isinstance(hit, dict) and hit.get("id"):
            return {"role": "assistant", "content":
                    f"[Dry run] Ember would answer here from \"{hit.get('title', 'this memory')}\" [#{hit['id']}]. "
                    "No credits were used."}
    return {"role": "assistant", "content":
            "[Dry run] Ember would answer here, but nothing in the archive matched yet. Add a memory first."}


def respond(messages: list[dict], purpose: str, tools: list[dict] | None,
            response_format: dict | None) -> dict:
    """Return an assistant message shaped like Ember's, without any network call."""
    if purpose.startswith("structure_entry"):
        return {"role": "assistant", "content": _structure(messages)}
    if purpose == "interview_answer":
        return {"role": "assistant", "content": "[Dry run] Your recorded answer would be written down here."}
    if purpose == "transcribe_question":
        return {"role": "assistant", "content": "[Dry run] Your spoken question would appear here"}
    if purpose == "ask":
        return _ask(messages, tools)
    return {"role": "assistant", "content": "[Dry run] Placeholder reply."}
