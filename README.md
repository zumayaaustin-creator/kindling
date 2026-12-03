# Kindling

**A family's generational knowledge, kept and asked, on Muse Ember.**

Every family has knowledge that lives in one person's head or on one stained index card: how Grandma made tamales, what Great-grandpa did in the war, the song sung at every birthday, how Dad sharpens a knife, where the family came from. When that person is gone, so is the knowledge.

Kindling is a small web app where a family adds that knowledge in whatever form it already exists, and Muse Ember turns it into an archive the whole family can search and ask questions of.

- **Add a memory, however it exists.** Type a story, recipe, tradition, how-to or letter. Photograph the handwritten recipe card. **Record Grandpa telling the story** right in the browser. **Upload a video** of Mom folding tamales.
- **Ember files it.** One Ember call reads the words, looks at the photos, listens to the recordings and watches the videos, then returns a structured record: title, kind, summary, era, people (with family relations), places, tags, a verbatim transcription of handwriting and speech, and **three follow-up questions to ask the storyteller next**, so the archive grows richer each visit. The original photos, recordings and videos stay attached.
- **Continue the story.** Open a memory and press **Continue the story** for a campfire-style interview: one follow-up question at a time in large type, a glowing ember to tap and answer out loud (or type). Ember writes the answer down and adds it to the memory, with the recording kept beside it.
- **See the archive three ways.** **Cards** show each memory's photo and a play button for its recording. **Timeline** lays memories out by decade. **Connections** draws the family as a graph: tap a person and every memory tied to them lights up.
- **Play a memory.** **Play this memory** turns it into a short reel: the photo drifts slowly (a Ken Burns pan), the words fade in a line at a time, and the family's own recording plays underneath. A memory with no recording plays as a silent documentary, with an optional quiet fire crackle made by the browser and an optional **Archivist reads** narrator (the browser's built-in computer voice, clearly labelled as not a family member). Kindling never imitates a relative's voice. At the end of a silent reel, **lend your voice**: read the memory aloud and the recording is kept with it. To redo a recording, open the memory, press **Remove recording** under it, then **Record a reading**. None of this calls Ember.
- **The originals stay in view.** A memory's detail page puts the original photo next to Ember's transcription (the Artifact Lens), so you can check the handwriting against the reading.
- **Browse by person.** Everyone Ember finds named becomes a person page, linked to every memory that mentions them.
- **Ask the family, out loud or typed.** "How did Grandma make her tamales?" Press Speak to ask by voice; Ember transcribes the question first. Ember runs as a small tool-calling agent over the archive (search, read an entry, list people), answers only from what the family recorded, and cites each fact back to its entry like `[#12]`. Under the answer, each cited memory shows up as evidence with its photo or a playable clip. If the archive doesn't say, it says so and suggests who to ask.
- **Token trace built in.** Every Ember call is logged with its prompt, reply, token counts and cost. A live meter shows what the app has spent, and you can set an optional spending cap.

All AI in Kindling runs on **Muse Ember (`muse-ember-1.0`) through the Meta Model API**. No other model is used anywhere. The archive stays on your own computer (SQLite + local files).

## Install

### Quick install

Already have Python 3.10+ and git? Five commands:

```bash
git clone https://github.com/zumayaaustin-creator/kindling.git
cd kindling
cp .env.example .env          # Windows: copy .env.example .env
# open .env and put your key after MODEL_API_KEY=
python3 -m kindling           # Windows and Android: python -m kindling
```

Then open the address it prints (normally http://127.0.0.1:8765) in your browser. New to this? Follow steps 1 to 4 below.

### 1. What you need

| | Why |
|---|---|
| **Python 3.10 or newer** | Runs the app. Kindling uses only Python's standard library, so there is nothing else to install with pip. |
| **git** (optional) | Downloads the code. You can download a ZIP instead. |
| **A web browser** | Chrome, Edge, Firefox or Safari. This is where you use the app. |
| **A Meta Model API key** | Lets the app call Muse Ember. Create one at [dev.meta.ai](https://dev.meta.ai). |

### 2. Install Python and git

Check first. Open a terminal (Windows: **Command Prompt** or **PowerShell**; Mac: **Terminal**) and run:

```bash
python3 --version    # Windows: python --version
git --version
```

If both print a version (Python must be 3.10 or higher), skip to step 3. Otherwise install what's missing:

**Windows**
1. Download Python from [python.org/downloads](https://www.python.org/downloads/) and run the installer.
2. On the first screen, tick **Add python.exe to PATH**, then click **Install Now**.
3. Download git from [git-scm.com/download/win](https://git-scm.com/download/win) and install it with the default options.
4. Close and reopen your terminal so it picks up the new programs.

On Windows the command is `python` (or `py`), not `python3`.

**macOS**
1. Install Python from [python.org/downloads](https://www.python.org/downloads/), or with Homebrew: `brew install python`.
2. git: run `xcode-select --install` and accept the prompt, or `brew install git`.

**Linux, or Windows with WSL (Ubuntu/Debian)**
```bash
sudo apt update
sudo apt install python3 git
```
Fedora: `sudo dnf install python3 git`.

**Android (Termux)**
1. Install **Termux** from [F-Droid](https://f-droid.org/packages/com.termux/). The Google Play version is out of date and won't install packages.
2. Open Termux and run:
   ```bash
   pkg update
   pkg install python git
   ```
3. In Termux the command is `python`, not `python3`.

### 3. Download Kindling

With git:
```bash
git clone https://github.com/zumayaaustin-creator/kindling.git
cd kindling
```

Without git: on the [GitHub page](https://github.com/zumayaaustin-creator/kindling), click the green **Code** button, then **Download ZIP**. Unzip it and open a terminal inside the unzipped folder (it may be called `kindling-main`).

Every command from here on is run **inside that folder**.

### 4. Add your API key

Kindling reads your key from a file named `.env` in the folder. Make it from the example file:

| System | Command to create it | Command to edit it |
|---|---|---|
| macOS / Linux / WSL | `cp .env.example .env` | `nano .env` |
| Windows (Command Prompt or PowerShell) | `copy .env.example .env` | `notepad .env` |
| Android (Termux) | `cp .env.example .env` | `nano .env` |

In the file, change the line `MODEL_API_KEY=` so your key follows the equals sign, with no spaces or quotes:

```
MODEL_API_KEY=paste-your-key-here
```

Save and close (in nano: **Ctrl+O**, **Enter**, then **Ctrl+X**). The `.env` file is listed in `.gitignore`, so your key never gets uploaded with the code.

You can also skip the file and set the key in your terminal instead: `export MODEL_API_KEY=...` (Mac/Linux/Termux) or `$env:MODEL_API_KEY="..."` (PowerShell).

## Run it

From inside the kindling folder:

```bash
python3 -m kindling     # macOS, Linux, WSL
python -m kindling      # Windows and Android (Termux)
```

You should see:

```
  Kindling is running. Open this address in your browser:  http://127.0.0.1:8765
```

Open the address it prints, normally **http://127.0.0.1:8765**, in your browser. If that port is taken by another program, Kindling picks the next free one (8766, 8767…) and prints that address instead, so always use the one shown. On Android, open it in Chrome while Termux keeps running. To stop the app, press **Ctrl+C** in the terminal.

Your archive is saved in the `data/` folder inside kindling. Back up that folder to keep your family's memories.

Optional settings (dry run, spending cap, reasoning effort, port) are listed in `.env.example`.

## Test for free first

Dry run lets you check that everything works before spending any credits. Kindling makes no calls to Ember; every AI reply is a placeholder marked **[Dry run]**, and the spend meter stays at $0. Everything else is real: the microphone, playback, uploads, saving and search. You don't even need an API key for this.

1. Add this line to your `.env` file (see step 4 of Install), then start the app again:
   ```
   KINDLING_DRY_RUN=1
   ```
2. Check that a striped **Dry run: no Ember calls** banner shows at the top of the page.
3. Work through this list:
   - **Mic permission:** on **Add a memory**, press **Record a voice memory**. The browser should ask to use the microphone; allow it, talk for a few seconds, press **Stop recording**.
   - **Playback:** the recording appears under the buttons with a player. Press play and listen.
   - **Photo upload:** press **Add photos, recordings or videos** and pick a photo. A thumbnail appears. Try a short video too.
   - **Saved and searchable:** type a few words with a name (for example, "Grandma Rosa made bread every Sunday"), press **Save to the archive**, then search for one of the words on the **Archive** tab. Open the memory: the photo, recording and video should all be there.
   - **Output renders:** the saved memory shows a title, people, tags and three follow-up questions, all marked [Dry run]. On **Ask the family**, ask about it; the placeholder answer should link back to the memory, with the memory's photo or clip under it.
   - **Archive views:** on **Archive**, cards show the photo and a play button. Switch to **Timeline** and **Connections**; in Connections, pick a person and their memories light up.
   - **Player:** open a memory and press **Play this memory**. Try **Fire crackle** and **Archivist reads**. On a memory with no recording, the end of the reel asks you to lend your voice: record a few seconds and it plays back with your voice next time.
   - **Campfire:** open a memory, press **Continue the story**, tap the ember, say a sentence and tap it again. The placeholder answer is added to the memory and the next question appears.
   - **Spend:** the meter in the header still reads $0.0000.
4. When it all works, remove the `KINDLING_DRY_RUN` line (or set it to `0`), restart, and Ember takes over.
5. Memories you saved during the dry run keep their real words, photos and recordings, but their titles, people, tags and transcriptions are placeholders. To have Ember file them properly, stop Kindling (Ctrl+C) and run:
   ```
   python scripts/reprocess_dry_runs.py
   ```
   It makes one Ember call per dry-run memory (fractions of a cent each) and replaces only those placeholder fields. Add `--list` to see which memories it would re-file without calling Ember.

Dry-run calls are logged in `data/trace-dryrun.jsonl`, separate from the real token trace, so they never end up in the submission.

## Troubleshooting

| Problem | Fix |
|---|---|
| `python3: command not found` or `python: command not found` | Try the other name (`python` vs `python3`, or `py` on Windows). If neither works, Python isn't installed or isn't on PATH: reinstall it and, on Windows, tick **Add python.exe to PATH**. |
| `No module named kindling` | You're not inside the kindling folder. `cd` into it (the one that contains `README.md`) and run the command again. |
| A Python version older than 3.10 | Install a newer Python from python.org. |
| The browser won't open the page, or the terminal fills with lines like `GET /health 404` | Another program on your computer is using the same port, and its own checks are hitting Kindling. Update to the latest Kindling (`git pull`), which refuses to share a port and moves to a free one. Then open exactly the address the terminal prints. |
| `Kindling could not start. Another program is already using port …` | You set `KINDLING_PORT` to a port that's taken. Change it to another number (for example `KINDLING_PORT=8865`) in `.env`, or remove the line, and start again. |
| Windows: the app stops responding after you click in the terminal | Clicking inside a PowerShell or Command Prompt window can pause the program while text is selected. Press **Enter** or **Esc** in that window to resume. |
| A red banner says no API key is set | `.env` is missing, misnamed or in another folder. On Windows, Notepad may have saved it as `.env.txt`: run `ren .env.txt .env`. Restart the app after fixing it. |
| `HTTP 401` or `HTTP 403` when saving or asking | The key is wrong or has no credits. Copy it again from dev.meta.ai with no spaces, save `.env`, restart. |
| `Spending cap ... reached` | You set `EMBER_BUDGET_USD` and the app has spent that much. Raise it or remove the line, then restart. See **Spending and the optional cap** below. |
| The record or Speak button does nothing | The browser only allows the microphone on `http://127.0.0.1` or `http://localhost`. Use one of those addresses, and allow microphone access when the browser asks. |
| The same person shows up twice, like "Aunt Ruby" and "Ruby", or "Austin" and "Austin Zumaya" | New memories now match a name with or without a family title (Aunt, Uncle, Grandma, Grandfather and so on), and a first name alone with the one full name that starts with it. To merge people already in your archive, stop Kindling and run `python scripts/reprocess_dry_runs.py --names`. It costs nothing. Two different titles, like "Aunt Ruby" and "Grandma Ruby", stay two people, and so does "Austin" when the archive has two full names starting with Austin. |
| A video is replaced by still frames | Only MP4 files under 20 MB go to Ember whole. Others (like iPhone `.mov`) are sent as four frames plus their sound. This is expected. |

## Why Ember

This is exactly the work Ember is priced for: the same bounded job (read a memory, extract structure, transcribe handwriting) repeated over every card, letter and story a family owns, plus short tool-calling loops for questions. At $0.10 per 1M input tokens and $0.50 per 1M output, a family can digitize a whole recipe box for pennies. Reasoning effort is set to `low` on purpose, because Ember defaults to `max` and reasoning tokens bill as output.

## How it works

```
Browser (static/)            Kindling server (kindling/)               Meta Model API
 Add memory ──POST /api/entries──> agents.structure_entry ──chat/completions──> muse-ember-1.0
  text, photos, voice,               json_schema structured output,     (vision, audio,
  video (photos resized,             media as image_url / input_audio /  video + JSON)
  audio converted to WAV)            video_url parts
                                    archive.add_entry → SQLite + FTS5 index

 Ask ─────────POST /api/ask─────> agents.ask
                                    1. FTS search runs first (free), top hits go in the prompt
                                    2. Ember may call tools: search_archive, read_entry, list_people
                                    3. up to 4 tool rounds, then a cited answer
 Lend your voice ─POST /api/entries/<id>/voice──> archive.attach_voice (no Ember call)
 Remove recording ─DELETE /api/entries/<id>/media/<file>─> archive.remove_media (no Ember call)
 Campfire answer ─POST /api/entries/<id>/answer─> agents.transcribe_answer (one minimal call)
                                    archive.append_answer adds "Q: … A: …" to the memory
                                  every call → ember.chat → data/trace.jsonl (+ optional spending cap)
```

| File | What it does |
|---|---|
| `kindling/ember.py` | The only place that talks to the model. Optional spending cap, cost math, trace logging (images stored as a hash, not bytes). |
| `kindling/agents.py` | The Ember jobs: structuring an entry, transcribing a spoken question or a campfire answer, and the cited question-answering agent with its tools. |
| `kindling/archive.py` | SQLite schema, people linking, full-text search with BM25 ranking and snippets. |
| `kindling/server.py` | Standard-library HTTP server and JSON API. |
| `static/` | Single-page app, plain HTML/CSS/JS, no build step. Records from the microphone and converts audio to 16 kHz mono WAV in the browser. The Timeline and Connections views are drawn in the browser from the archive (plain SVG), with no extra Ember calls. |
| `scripts/export_trace.py` | Writes `TOKEN_TRACE.md` from the trace for the submission. |
| `tests/` | End-to-end tests against a local mock of the Chat Completions API. |

No third-party Python packages: Python 3.10+ and a browser are all you need (see **Install** above).

## Spending and the optional cap

Kindling pays Meta per token through your own API key. The meter in the header and the **Token trace** tab show what the app has spent so far. Typical costs at `low` effort are fractions of a cent per memory or question.

There is no spending cap by default. To set one, add a line like this to `.env` and restart:

```
EMBER_BUDGET_USD=5
```

Once the app has spent that much, it stops calling Ember and says so. Remove the line, or raise the number, to carry on. The cap counts only this app's calls, logged in `data/trace.jsonl`.

## Token trace for the submission

The app writes every Ember call to `data/trace.jsonl`. To produce a readable report:

```bash
python3 scripts/export_trace.py          # summary + one row per call (Windows/Termux: python)
python3 scripts/export_trace.py --full   # also every prompt and reply
```

This writes `TOKEN_TRACE.md`. The raw JSONL can also be downloaded from the Token trace tab.

## Tests

```bash
python3 -m unittest -v
```

The tests start a mock of the Chat Completions API locally, so they spend nothing. They cover dry-run mode, adding text, photo, voice and video entries, campfire answers, spoken questions, structured output, people linking, search, the tool-calling ask loop and its citations, cost math (including Meta's over-200K-token tier), the optional spending cap, input validation and path safety.

## Notes and limits

- Media formats: Meta documents Ember input as JPEG/PNG/WebP images, MP4 video and WAV/MP3 audio. The browser converts other audio (including microphone recordings) to WAV. Videos that aren't MP4, such as iPhone .mov files, or are over 20 MB, go to Ember as four still frames plus their soundtrack.
- Speech is transcribed by Ember itself, not the browser's speech recognition, so no other AI model is involved. If Ember returns no words for a recording, the app says so and keeps the recording.
- Microphone recording needs the page at http://127.0.0.1 or https, which is how the app runs by default.
- Kindling runs on one computer for one family. Sharing across a family's devices is the obvious next step.
- Ember is told to use only facts in what the family added and to cite them; it can still misread hard handwriting, so the original photo is always kept beside the transcription.

## License

MIT, see `LICENSE`.
