"""The jobs Muse Ember does in Kindling.

1. `structure_entry`: read what a family member added (typed words, photos
   of handwritten cards and letters, voice recordings, videos) and return a
   structured record: title, kind, people, era, places, tags, a verbatim
   transcription of handwriting and speech, and follow-up questions to ask
   the elder next.

2. `ask`: answer a family member's question from the archive. Ember gets
   the best search hits up front and can call tools (search, read an entry,
   list people) for up to a few rounds, then answers with [#id] citations.
"""
from __future__ import annotations

import json
import re

from . import archive, config, ember

STRUCTURE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["title", "kind", "summary", "era", "people", "places", "tags",
                 "transcription", "follow_up_questions"],
    "properties": {
        "title": {"type": "string", "description": "Short, warm title, max 8 words."},
        "kind": {"type": "string", "enum": archive.KINDS},
        "summary": {"type": "string", "description": "1-2 sentences."},
        "era": {"type": "string", "description": "Decade or year range if stated or clearly implied, else empty."},
        "people": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "relation"],
                "properties": {
                    "name": {"type": "string"},
                    "relation": {"type": "string", "description": "Family role as stated, e.g. 'grandmother'. Empty if unknown."},
                },
            },
        },
        "places": {"type": "array", "items": {"type": "string"}},
        "tags": {"type": "array", "items": {"type": "string"}, "description": "3-8 lowercase topic tags."},
        "transcription": {"type": "string", "description": "Verbatim text read from photos and words spoken in recordings or videos; empty if none."},
        "follow_up_questions": {
            "type": "array", "items": {"type": "string"},
            "description": "3 short questions a grandchild could ask the storyteller to capture what is missing.",
        },
    },
}

STRUCTURE_SYSTEM = (
    "You are the archivist for one family's knowledge archive. Families add stories, recipes, "
    "traditions, skills and how-tos, family history, letters and notes about people. "
    "Read what was added and return ONLY a JSON object matching the schema. Rules: "
    "use only facts present in the input; never invent names, dates or places; "
    "if photos are attached, transcribe all readable handwriting or print verbatim into "
    "'transcription', keeping line breaks and marking unreadable words as [illegible]; "
    "if voice recordings or videos are attached, transcribe what is said verbatim into "
    "'transcription' too (label each part, e.g. 'Recording 1:' or 'Video 1:', and mark "
    "unclear words as [inaudible]); for a video, also say in the summary what it shows "
    "(e.g. hands folding dough); if an attachment has no audible speech or you could not "
    "receive it, say so in 'transcription' rather than guessing; "
    "'people' lists real people named or clearly referred to (e.g. 'Grandma' with relation "
    "'grandmother'); pick the single best 'kind'; the follow-up questions should help the family "
    "capture missing details (quantities, who taught it, when, why it mattered)."
)


def audio_part(data_url: str) -> dict:
    """WAV/MP3 data URL -> Chat Completions input_audio part."""
    header, _, b64 = data_url.partition(",")
    fmt = "mp3" if "audio/mpeg" in header else "wav"
    return {"type": "input_audio", "input_audio": {"data": b64, "format": fmt}}


def media_parts(images: list[str], audio: list[str], video: list[str]) -> list[dict]:
    parts: list[dict] = []
    parts += [{"type": "image_url", "image_url": {"url": u}} for u in images]
    parts += [audio_part(u) for u in audio]
    parts += [{"type": "video_url", "video_url": {"url": u}} for u in video]
    return parts


def structure_entry(text: str, images: list[str], told_by: str = "",
                    audio: list[str] | None = None, video: list[str] | None = None) -> dict:
    """All media arrive as data URLs (data:image/jpeg;base64,... etc.)."""
    audio, video = audio or [], video or []
    intro = f"Added by: {told_by or 'a family member'}.\n"
    if text.strip():
        intro += f"Their words:\n\"\"\"\n{text.strip()}\n\"\"\"\n"
    if images:
        intro += f"{len(images)} photo(s) attached; transcribe them.\n"
    if audio:
        intro += f"{len(audio)} voice recording(s) attached; transcribe what is said.\n"
    if video:
        intro += f"{len(video)} video(s) attached; transcribe the speech and note what is shown.\n"
    content: list[dict] = [{"type": "text", "text": intro}] + media_parts(images, audio, video)
    messages = [{"role": "system", "content": STRUCTURE_SYSTEM},
                {"role": "user", "content": content}]
    rf = {"type": "json_schema",
          "json_schema": {"name": "family_entry", "strict": True, "schema": STRUCTURE_SCHEMA}}
    try:
        msg = ember.chat(messages, purpose="structure_entry", effort=config.EFFORT_STRUCTURE,
                         response_format=rf)
    except ember.EmberError as e:
        # If this endpoint rejects json_schema, fall back to plain JSON instructions once.
        if "HTTP 400" not in str(e) or "response_format" not in str(e):
            raise
        messages[0]["content"] += " Schema: " + json.dumps(STRUCTURE_SCHEMA)
        msg = ember.chat(messages, purpose="structure_entry_retry", effort=config.EFFORT_STRUCTURE)
    data = ember.parse_json(msg.get("content"))
    data.setdefault("people", [])
    data.setdefault("tags", [])
    return data


def transcribe_question(audio_data_url: str) -> str:
    """Turn a spoken question into text so it can go through `ask`."""
    messages = [
        {"role": "system", "content": "Transcribe the spoken question in the audio exactly. "
                                      "Reply with only the words spoken, nothing else. "
                                      "If there is no audible speech, reply with an empty string."},
        {"role": "user", "content": [{"type": "text", "text": "Transcribe this."}, audio_part(audio_data_url)]},
    ]
    msg = ember.chat(messages, purpose="transcribe_question", effort="minimal")
    return (msg.get("content") or "").strip().strip('"')


def transcribe_answer(audio_data_url: str, question: str) -> str:
    """Write down a recorded answer to a Campfire Interview question."""
    messages = [
        {"role": "system", "content": "A family member is answering an interview question about their "
                                      "family's history. Transcribe their spoken answer verbatim. Reply with only "
                                      "the words spoken; mark unclear words as [inaudible]. If there is no "
                                      "audible speech, reply with an empty string."},
        {"role": "user", "content": [{"type": "text", "text": f"The question was: {question}"},
                                     audio_part(audio_data_url)]},
    ]
    msg = ember.chat(messages, purpose="interview_answer", effort="minimal")
    return (msg.get("content") or "").strip().strip('"')


# ---------------------------------------------------------------- ask

TOOLS = [
    {"type": "function", "function": {
        "name": "search_archive",
        "description": "Full-text search over the family archive. Returns matching entries with id, title, kind, people, era and a snippet.",
        "parameters": {"type": "object", "additionalProperties": False, "required": ["query"],
                       "properties": {
                           "query": {"type": "string", "description": "Keywords, e.g. 'tamales masa' or 'army 1944'."},
                           "kind": {"type": "string", "enum": archive.KINDS + [""],
                                    "description": "Optional filter; empty for all."}}}}},
    {"type": "function", "function": {
        "name": "read_entry",
        "description": "Read one entry in full: original words, transcription of photos, people, era.",
        "parameters": {"type": "object", "additionalProperties": False, "required": ["id"],
                       "properties": {"id": {"type": "integer"}}}}},
    {"type": "function", "function": {
        "name": "list_people",
        "description": "List everyone in the archive with their family relation and how many entries mention them.",
        "parameters": {"type": "object", "additionalProperties": False, "properties": {}}}},
]

ASK_SYSTEM = (
    "You answer questions for a family using ONLY their own archive of stories, recipes, "
    "traditions, skills, history and letters. Use the tools to look things up; read an entry "
    "before relying on details from it. Cite every fact with the entry id in square brackets "
    "like [#12]. If the archive does not say, say so plainly and suggest who in the family might "
    "know and what to ask them. Keep answers warm and short (under 180 words). For a recipe or "
    "how-to, give the steps as written in the entry, without adding your own."
)

MAX_TOOL_ROUNDS = 4


def _compact(e: dict) -> dict:
    return {"id": e["id"], "title": e["title"], "kind": e["kind"], "era": e["era"],
            "people": [p["name"] for p in e["people"]], "snippet": (e.get("snippet") or "")[:300]}


def run_tool(name: str, args: dict) -> object:
    if name == "search_archive":
        return [_compact(e) for e in archive.search(args.get("query", ""), args.get("kind", ""), limit=8)]
    if name == "read_entry":
        e = archive.get_entry(int(args.get("id", 0)))
        if not e:
            return {"error": "no entry with that id"}
        return {"id": e["id"], "title": e["title"], "kind": e["kind"], "era": e["era"],
                "told_by": e["told_by"], "people": [f"{p['name']} ({p['relation'] or p['role']})" for p in e["people"]],
                "places": e["places"], "words": e["original_text"][:4000],
                "transcription": e["transcription"][:4000]}
    if name == "list_people":
        return archive.list_people()[:80]
    return {"error": f"unknown tool {name}"}


def ask(question: str) -> dict:
    hits = [_compact(e) for e in archive.search(question, limit=5)]
    steps = [{"tool": "search_archive", "args": {"query": question}, "found": len(hits), "auto": True}]
    messages: list[dict] = [
        {"role": "system", "content": ASK_SYSTEM},
        {"role": "user", "content": (
            f"Question: {question}\n\nTop search results already run for you "
            f"(call tools for more):\n{json.dumps(hits, ensure_ascii=False)}")},
    ]
    answer = ""
    for round_no in range(MAX_TOOL_ROUNDS + 1):
        last = round_no == MAX_TOOL_ROUNDS
        msg = ember.chat(messages, purpose="ask", effort=config.EFFORT_ASK,
                         tools=None if last else TOOLS)
        calls = msg.get("tool_calls") or []
        if not calls:
            answer = (msg.get("content") or "").strip()
            break
        messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
        for call in calls:
            fn = call.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            result = run_tool(fn.get("name", ""), args)
            steps.append({"tool": fn.get("name"), "args": args,
                          "found": len(result) if isinstance(result, list) else 1})
            messages.append({"role": "tool", "tool_call_id": call.get("id", ""),
                             "content": json.dumps(result, ensure_ascii=False)})
    cited = sorted({int(n) for n in re.findall(r"\[#(\d+)\]", answer)})
    sources = [e for e in (archive.get_entry(i) for i in cited) if e]
    return {
        "answer": answer or "I couldn't find an answer in the archive.",
        "sources": [{"id": e["id"], "title": e["title"], "kind": e["kind"], "era": e["era"],
                     "images": e["images"]} for e in sources],
        "steps": steps,
    }
