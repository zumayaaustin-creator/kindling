# Kindling

**A family's generational knowledge, kept and asked, on Muse Ember.**

Every family has knowledge that lives in one person's head or on one stained index card: how Grandma made tamales, what Great-grandpa did in the war, the song sung at every birthday, how Dad sharpens a knife, where the family came from. When that person is gone, so is the knowledge.

Kindling is a small web app where a family adds that knowledge in whatever form it already exists, and Muse Ember turns it into an archive the whole family can search and ask questions of.

- **Add a memory, however it exists.** Type a story, recipe, tradition, how-to or letter. Photograph the handwritten recipe card. **Record Grandpa telling the story** right in the browser. **Upload a video** of Mom folding tamales.
- **Ember files it.** One Ember call reads the words, looks at the photos, listens to the recordings and watches the videos, then returns a structured record: title, kind, summary, era, people (with family relations), places, tags, a verbatim transcription of handwriting and speech, and **three follow-up questions to ask the storyteller next**, so the archive grows richer each visit. The original photos, recordings and videos stay attached.
- **Browse by person.** Everyone Ember finds named becomes a person page, linked to every memory that mentions them.
- **Ask the family, out loud or typed.** "How did Grandma make her tamales?" Press Speak to ask by voice; Ember transcribes the question first. Ember runs as a small tool-calling agent over the archive (search, read an entry, list people), answers only from what the family recorded, and cites each fact back to its entry like `[#12]`. If the archive doesn't say, it says so and suggests who to ask.
- **Token trace built in.** Every Ember call is logged with its prompt, reply, token counts and cost. A live meter shows spend against a hard budget, and the app refuses to call Ember once the budget is reached.

All AI in Kindling runs on **Muse Ember (`muse-ember-1.0`) through the Meta Model API**. No other model is used anywhere. The archive stays on your own computer (SQLite + local files).

## Why Ember

This is exactly the work Ember is priced for: the same bounded job (read a memory, extract structure, transcribe handwriting) repeated over every card, letter and story a family owns, plus short tool-calling loops for questions. At $0.10 per 1M input tokens and $0.50 per 1M output, a family can digitize a whole recipe box for pennies. Reasoning effort is set to `low` on purpose, because Ember defaults to `max` and reasoning tokens bill as output.

## How it works

```
Browser (static/)            Kindling server (kindling/)               Meta Model API
 Add memory ──POST /api/entries──> agents.structure_entry ──chat/completions──> muse-ember-1.0
  text + photos (resized             json_schema structured output,          (vision + JSON)
  to 1600px in the browser)          images as base64 data URLs
                                    archive.add_entry → SQLite + FTS5 index

 Ask ─────────POST /api/ask─────> agents.ask
                                    1. FTS search runs first (free), top hits go in the prompt
                                    2. Ember may call tools: search_archive, read_entry, list_people
                                    3. up to 4 tool rounds, then a cited answer
                                  every call → ember.chat → data/trace.jsonl (+ budget guard)
```

| File | What it does |
|---|---|
| `kindling/ember.py` | The only place that talks to the model. Budget guard, cost math, trace logging (images stored as a hash, not bytes). |
| `kindling/agents.py` | The two Ember jobs: structuring an entry and the cited question-answering agent with its tools. |
| `kindling/archive.py` | SQLite schema, people linking, full-text search with BM25 ranking and snippets. |
| `kindling/server.py` | Standard-library HTTP server and JSON API. |
| `static/` | Single-page app, plain HTML/CSS/JS, no build step. Records from the microphone and converts audio to 16 kHz mono WAV in the browser. |
| `scripts/export_trace.py` | Writes `TOKEN_TRACE.md` from the trace for the submission. |
| `tests/` | End-to-end tests against a local mock of the Chat Completions API. |

No third-party Python packages. Python 3.10+ and a browser are all you need.

## Run it

1. Get a Meta Model API key at [dev.meta.ai](https://dev.meta.ai).
2. In this folder, copy the example settings file and put your key in it:
   ```bash
   cp .env.example .env
   # then edit .env so it reads: MODEL_API_KEY=your-key
   ```
   `.env` is in `.gitignore`, so the key never goes into the repo.
3. Start the app:
   ```bash
   python3 -m kindling
   ```
4. Open http://127.0.0.1:8000

Optional settings live in `.env.example` (budget, reasoning effort, port).

## Budget

The hackathon's $10 covers *all* Meta Model API use, so the app stops itself at **$8.00** by default (`EMBER_BUDGET_USD`), leaving room for testing outside the app. The meter in the header and the **Token trace** tab show live spend. Typical costs at `low` effort are fractions of a cent per memory or question.

## Token trace for the submission

The app writes every Ember call to `data/trace.jsonl`. To produce a readable report:

```bash
python3 scripts/export_trace.py          # summary + one row per call
python3 scripts/export_trace.py --full   # also every prompt and reply
```

This writes `TOKEN_TRACE.md`. The raw JSONL can also be downloaded from the Token trace tab.

## Tests

```bash
python3 -m unittest -v
```

The tests start a mock of the Chat Completions API locally, so they spend nothing. They cover adding text and photo entries, structured output, people linking, search, the tool-calling ask loop and its citations, cost math (including Meta's over-200K-token tier), the budget guard, input validation and path safety.

## Notes and limits

- Media formats: Meta documents Ember input as JPEG/PNG/WebP images, MP4 video and WAV/MP3 audio. The browser converts other audio (including microphone recordings) to WAV. Videos that aren't MP4, such as iPhone .mov files, or are over 20 MB, go to Ember as four still frames plus their soundtrack.
- Speech is transcribed by Ember itself, not the browser's speech recognition, so no other AI model is involved. If Ember returns no words for a recording, the app says so and keeps the recording.
- Microphone recording needs the page at http://127.0.0.1 or https, which is how the app runs by default.
- Kindling runs on one computer for one family. Sharing across a family's devices is the obvious next step.
- Ember is told to use only facts in what the family added and to cite them; it can still misread hard handwriting, so the original photo is always kept beside the transcription.

## License

MIT, see `LICENSE`.
