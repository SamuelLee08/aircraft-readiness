"""Things all three stages share: folders, the as-of time, columns, CSV helpers."""
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
CLEAN_DIR = ROOT / "data" / "clean"
DB_PATH = ROOT / "data" / "readiness.db"
SCHEMA_PATH = ROOT / "sql" / "schema.sql"

# The pretend moment the data was produced. Fixed, so we never read the clock.
AS_OF = "2026-01-01T00:00:00Z"

TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"  # the only format the database accepts

# Columns of each table, in schema order. The first column is always the ID.
# Tables are listed parents first, which is also the order for loading.
COLUMNS = {
    "aircraft": ["tail_number", "model", "joined_fleet_at", "left_fleet_at"],
    "part": ["part_number", "part_name", "category"],
    "flight": ["flight_id", "tail_number", "took_off_at", "landed_at"],
    "maintenance_event": ["event_id", "tail_number", "maintenance_type", "reason",
                          "is_grounding", "started_at", "ended_at"],
    "part_request": ["request_id", "event_id", "part_number", "quantity",
                     "requested_at", "arrived_at", "cancelled_at"],
}


def to_text(moment):
    """datetime -> '2025-01-31T08:00:00Z'."""
    return moment.astimezone(timezone.utc).strftime(TIME_FORMAT)


def to_time(text):
    """'2025-01-31T08:00:00Z' -> datetime. Fails on any other format."""
    return datetime.strptime(text, TIME_FORMAT).replace(tzinfo=timezone.utc)


def read_csv(path):
    """Read every cell as plain text; an empty cell is ''. Pandas guesses nothing.

    Blank lines are kept as empty rows, so that row positions still match line numbers."""
    if not path.exists():
        raise SystemExit(f"Missing {path}. Run the earlier pipeline stage first.")
    # Blank lines are kept, so a blank first line would be mistaken for the header.
    with path.open(encoding="utf-8-sig") as file:
        if not file.readline().strip():
            raise SystemExit(f"No header in {path}. Line 1 must hold the column names, not be blank.")
    return pd.read_csv(path, dtype=str, keep_default_na=False, skip_blank_lines=False)


def write_csv(rows, columns, path):
    """Write rows (a list of dicts or a DataFrame) with a fixed column order."""
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=columns).to_csv(path, index=False, lineterminator="\n")
