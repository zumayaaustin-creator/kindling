"""Re-file memories that were saved while dry run was on, with real Ember.

Dry-run memories keep the family's real words, photos and recordings, but their
AI fields (title, summary, people, tags, transcription, follow-up questions)
are placeholders marked [Dry run]. This sends each one through the normal Ember
filing call and replaces only those fields. It also merges names that are the
same person, like "Aunt Ruby" and "Ruby" or "Austin" and "Austin Zumaya"
($0, no Ember call).

Stop Kindling first (Ctrl+C), turn dry run off in .env, then:

    python scripts/reprocess_dry_runs.py          # list, merge names, re-file
    python scripts/reprocess_dry_runs.py --list   # only list what would be re-filed
    python scripts/reprocess_dry_runs.py --names  # only merge names ($0)
"""
import argparse
import base64
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from kindling import agents, archive, config, ember  # noqa: E402

MIME = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
        ".wav": "audio/wav", ".mp3": "audio/mpeg", ".mp4": "video/mp4"}


def data_url(path: Path) -> str:
    return f"data:{MIME[path.suffix]};base64," + base64.b64encode(path.read_bytes()).decode()


def media_for(entry: dict) -> tuple[list[str], list[str], list[str], list[str]]:
    uploads = config.DATA_DIR / "uploads"
    images, audio, video, missing = [], [], [], []
    for name in entry["images"]:
        f = uploads / name
        if not f.is_file() or f.suffix not in MIME:
            missing.append(name)
            continue
        kind = MIME[f.suffix].split("/")[0]
        {"image": images, "audio": audio, "video": video}[kind].append(data_url(f))
    return images[:6], audio[:6], video[:2], missing


def merge_names() -> None:
    result = archive.merge_name_duplicates()
    for old, new in result["merged"]:
        print(f"  Merged \"{old}\" into \"{new}\"")
    if result["skipped"]:
        print("  Left alone (could be different people): " + ", ".join(result["skipped"]))
    if not result["merged"] and not result["skipped"]:
        print("  No duplicate names found.")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):  # Windows consoles can't print every character in a title
        sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--list", action="store_true", help="only list the dry-run memories")
    ap.add_argument("--names", action="store_true", help="only merge duplicate names ($0)")
    args = ap.parse_args()

    ids = archive.dry_run_entry_ids()
    print(f"Archive: {config.DATA_DIR}")
    if args.list:
        for i in ids:
            e = archive.get_entry(i)
            print(f"  #{i}  {e['title']}  ({len(e['images'])} attachment(s))")
        print(f"{len(ids)} memory(ies) would be re-filed with Ember.")
        return 0

    print("Merging names that are the same person:")
    merge_names()
    if args.names:
        return 0

    if not ids:
        print("No [Dry run] memories to re-file.")
        return 0
    if config.DRY_RUN:
        print("\nDry run is still on, so this would only make new placeholders.\n"
              "Turn it off in .env (delete the KINDLING_DRY_RUN line or put # in front of it), then run this again.")
        return 1
    if not config.API_KEY:
        print("\nMODEL_API_KEY is not set in .env, so Ember can't be called.")
        return 1

    print(f"\nRe-filing {len(ids)} memory(ies) with Ember ({config.MODEL}):")
    spent_before = ember.spent_usd()
    done = 0
    for i in ids:
        e = archive.get_entry(i)
        images, audio, video, missing = media_for(e)
        words = archive.clean_dry_run_text(e["original_text"])
        print(f"  #{i}: {len(images)} photo(s), {len(audio)} recording(s), {len(video)} video(s)"
              + (f", {len(missing)} file(s) not found" if missing else "") + " ...", end=" ", flush=True)
        try:
            structured = agents.structure_entry(words, images, e["told_by"], audio=audio, video=video)
        except ember.BudgetExceeded as err:
            print(f"stopped: {err}")
            break
        except ember.EmberError as err:
            print(f"failed, left as it was: {err}")
            continue
        new = archive.update_ai_fields(i, structured)
        done += 1
        print(f"now \"{new['title']}\"")

    print("\nMerging names again after re-filing:")
    merge_names()
    print(f"\nRe-filed {done} of {len(ids)}. Ember cost for this run: ${ember.spent_usd() - spent_before:.4f}")
    print("Start Kindling again (python -m kindling) and refresh the page.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
