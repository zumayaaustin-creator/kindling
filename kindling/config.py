"""Settings, read from environment variables or a local .env file.

Nothing secret is ever written to disk by the app. Put your key in `.env`
(which git ignores) or export it in your shell.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        # Real environment variables win over the file.
        os.environ.setdefault(key, value)


_load_dotenv(ROOT / ".env")


def get(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


API_KEY = get("MODEL_API_KEY")
BASE_URL = get("EMBER_BASE_URL", "https://api.meta.ai/v1").rstrip("/")
MODEL = get("EMBER_MODEL", "muse-ember-1.0")
# Reasoning effort: minimal | low | medium | high | max. Ember defaults to max
# when unset, and reasoning tokens bill as output, so we pick it on purpose.
EFFORT_STRUCTURE = get("EMBER_EFFORT_STRUCTURE", "low")
EFFORT_ASK = get("EMBER_EFFORT_ASK", "low")
# Optional hard stop on the app's own Ember spend, in USD. Unset (the default)
# means no cap: the app just shows what it has spent.
def _budget() -> float | None:
    raw = get("EMBER_BUDGET_USD").strip()
    try:
        value = float(raw) if raw else 0.0
    except ValueError:
        value = 0.0
    return value if value > 0 else None


BUDGET_USD = _budget()
TIMEOUT_S = float(get("EMBER_TIMEOUT_S", "120"))

DATA_DIR = Path(get("KINDLING_DATA_DIR", str(ROOT / "data"))).resolve()
HOST = get("KINDLING_HOST", "127.0.0.1")
PORT = int(get("KINDLING_PORT", "8000"))

# Meta Model API list price for muse-ember-1.0, USD per 1M tokens.
PRICE = {
    "standard": {"input": 0.10, "cached": 0.004, "output": 0.50},
    # Whole request bills at this tier once input passes 200K tokens.
    "long": {"input": 0.30, "cached": 0.012, "output": 1.50},
}
LONG_CONTEXT_THRESHOLD = 200_000
