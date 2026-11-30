"""Turn data/trace.jsonl into TOKEN_TRACE.md for the hackathon submission.

    python3 scripts/export_trace.py            # writes TOKEN_TRACE.md
    python3 scripts/export_trace.py --full     # also includes every prompt and reply
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from kindling import config, ember  # noqa: E402


def main(full: bool) -> None:
    s = ember.summary()
    rows = ember.read_trace()
    t = s["totals"]
    out = [
        "# Muse Ember token trace",
        "",
        f"Model: `{s['model']}` via the Meta Model API (`{config.BASE_URL}`). "
        "Every AI call in Kindling goes through `kindling/ember.py`, which writes one line per call to `data/trace.jsonl`.",
        "",
        "| Calls | Input tokens | Output tokens | Reasoning tokens | Cost (USD) |",
        "|---:|---:|---:|---:|---:|",
        f"| {t['calls']} | {t['prompt_tokens']:,} | {t['completion_tokens']:,} | {t['reasoning_tokens']:,} | ${t['cost_usd']:.4f} |",
        "",
        "Cost uses Meta's list price for muse-ember-1.0: $0.10 per 1M input, $0.004 per 1M cached input, "
        "$0.50 per 1M output (requests up to 200K input tokens).",
        "",
        "## By purpose",
        "",
        "| Purpose | Calls | Tokens | Cost (USD) |",
        "|---|---:|---:|---:|",
    ]
    for k, v in s["by_purpose"].items():
        out.append(f"| {k} | {v['calls']} | {v['tokens']:,} | ${v['cost_usd']:.4f} |")
    out += ["", "## Every call", "",
            "| # | Time (UTC) | Purpose | Effort | In | Out | Reasoning | Cost | Response id |",
            "|---:|---|---|---|---:|---:|---:|---:|---|"]
    for i, r in enumerate(rows, 1):
        u = r.get("usage") or {}
        rt = (u.get("completion_tokens_details") or {}).get("reasoning_tokens", "")
        purpose = r.get("purpose", "") + (" (error)" if r.get("error") else "")
        out.append(f"| {i} | {r.get('ts','')} | {purpose} | {r.get('reasoning_effort','')} | "
                   f"{u.get('prompt_tokens','')} | {u.get('completion_tokens','')} | {rt} | "
                   f"${float(r.get('cost_usd') or 0):.6f} | {r.get('id') or ''} |")
    if full:
        out += ["", "## Prompts and replies", ""]
        for i, r in enumerate(rows, 1):
            out += [f"### Call {i}: {r.get('purpose')}", "", "```json",
                    json.dumps({"messages": r.get("messages"), "response": r.get("response"),
                                "error": r.get("error")}, ensure_ascii=False, indent=2)[:20000],
                    "```", ""]
    path = config.ROOT / "TOKEN_TRACE.md"
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"Wrote {path} ({t['calls']} calls, ${t['cost_usd']:.4f})")


if __name__ == "__main__":
    main("--full" in sys.argv)
