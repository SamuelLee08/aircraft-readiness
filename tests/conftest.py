"""Shared set-up. pytest loads this file automatically before the tests.

A "fixture" is a function whose result pytest hands to any test that names it.

SAFETY: every test works in its own temporary folder. The `project` fixture is
"autouse", so all four pipeline modules point at that folder even if a test forgets.
"""
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "src"))

import clean  # noqa: E402  (these imports need the path line above)
import common  # noqa: E402
import generate  # noqa: E402
import load  # noqa: E402

# Small, correct data. Tests add one or two odd rows to it.
GOOD = {
    "aircraft": ["FAKE-001,Pretend Teapot,2022-01-01T00:00:00Z,",
                 "FAKE-002,Pretend Teapot,2022-01-01T00:00:00Z,2025-06-01T00:00:00Z"],
    "part": ["FAKE-P001,Pretend pump,hydraulics"],
    "flight": ["1,FAKE-001,2025-01-10T08:00:00Z,2025-01-10T09:00:00Z"],
    "maintenance_event":
        ["1,FAKE-001,unscheduled,hydraulics,1,2025-02-01T00:00:00Z,2025-02-03T00:00:00Z"],
    "part_request": ["1,1,FAKE-P001,1,2025-02-01T01:00:00Z,2025-02-02T00:00:00Z,"],
}
# One row to repair and one to reject, so ordinary tests run both paths. The cleaner once
# crashed with nothing to do; test_clean_edge_inputs.py leaves these out to check that.
SOMETHING_TO_DO = ["901, FAKE-001,2025-01-11T08:00:00Z,2025-01-11T09:00:00Z",
                   "902,FAKE-999,2025-01-11T08:00:00Z,2025-01-11T09:00:00Z"]


def point_modules_at(folder, patch):
    paths = {"ROOT": folder, "RAW_DIR": folder / "data" / "raw",
             "CLEAN_DIR": folder / "data" / "clean", "DB_PATH": folder / "data" / "readiness.db"}
    for module in (common, generate, clean, load):
        for name, path in paths.items():
            if hasattr(module, name):
                patch.setattr(module, name, path)


class Project:
    """A throwaway project folder, with short helpers for tests."""

    def __init__(self, folder):
        self.raw = folder / "data" / "raw"
        self.clean = folder / "data" / "clean"
        self.db = folder / "data" / "readiness.db"

    def write_raw(self, filler=True, **extra_or_replaced):
        """Write GOOD plus extra rows. `flight=[...]` adds rows; `only_flight=[...]` replaces them."""
        self.raw.mkdir(parents=True, exist_ok=True)
        for table, good_rows in GOOD.items():
            rows = extra_or_replaced.get(f"only_{table}", good_rows) + extra_or_replaced.get(table, [])
            if table == "flight" and filler:
                rows = rows + SOMETHING_TO_DO
            header = ",".join(common.COLUMNS[table])
            (self.raw / f"{table}.csv").write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")

    def run_clean(self, **rows):
        self.write_raw(**rows)
        clean.main()

    def rows(self, name):
        """Rows of a cleaned file as a list of dicts of text."""
        return common.read_csv(self.clean / f"{name}.csv").to_dict("records")

    def ids(self, table):
        """IDs that survived cleaning, without the filler row."""
        return [r[common.COLUMNS[table][0]] for r in self.rows(table)
                if r[common.COLUMNS[table][0]] != "901"]

    def reasons(self, table):
        """{ID: why it was rejected}, without the filler row. Repeated IDs give a list."""
        found = {}
        for row in self.rows("rejected_rows"):
            if row["source_table"] == table and row["row_id"] != "902":
                found.setdefault(row["row_id"], []).append(row["reason"])
        return found


@pytest.fixture(autouse=True)
def project(tmp_path, monkeypatch):
    point_modules_at(tmp_path, monkeypatch)
    return Project(tmp_path)


@pytest.fixture(scope="session")
def full_run(tmp_path_factory):
    """The whole pipeline, run once in a temporary folder and shared (tests only read it)."""
    folder = tmp_path_factory.mktemp("full_run")
    with pytest.MonkeyPatch.context() as patch:
        point_modules_at(folder, patch)
        generate.main()
        clean.main()
        load.main()
    return Project(folder)


@pytest.fixture
def loaded(full_run):
    """A read-only connection to the database that full_run built."""
    conn = sqlite3.connect(f"file:{full_run.db}?mode=ro", uri=True)
    yield conn
    conn.close()


@pytest.fixture(scope="session", autouse=True)
def real_data_is_untouched():
    """Fails the run if any test changes the project's own data/ folder."""
    def snapshot():
        return {p: (p.stat().st_mtime_ns, p.read_bytes())
                for p in (ROOT / "data").rglob("*") if p.is_file()}
    before = snapshot()
    yield
    assert snapshot() == before, "A test wrote into the real data/ folder"
