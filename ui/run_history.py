"""Append-only local log of dashboard runs, so the UI can show real before/after
confidence trends (e.g. the simulator calibration fix) instead of a single snapshot.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

LOG_PATH = Path(__file__).parent / "data" / "run_history.jsonl"


def append_run(gender: str | None, persona: str | None, overall_confidence_pct: float,
               ranking: list[dict], note: str = "", timestamp: str | None = None) -> None:
    LOG_PATH.parent.mkdir(exist_ok=True)
    entry = {
        "timestamp": timestamp or datetime.now(timezone.utc).isoformat(),
        "gender": gender,
        "persona": persona,
        "overall_confidence_pct": overall_confidence_pct,
        "ranking": ranking,
        "note": note,
    }
    with open(LOG_PATH, "a") as f:
        f.write(json.dumps(entry) + "\n")


def load_history() -> list[dict]:
    if not LOG_PATH.exists():
        return []
    with open(LOG_PATH) as f:
        return [json.loads(line) for line in f if line.strip()]
