"""Is loading safe, and does the same seed always give the same files?"""
import sqlite3

import pytest

import clean
import generate
import load


def count(db, table):
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()


def test_blank_becomes_null_and_numbers_become_integers(project):
    project.run_clean(maintenance_event=["2,FAKE-001,scheduled,engine,0,2025-03-01T00:00:00Z,"])
    load.main()
    conn = sqlite3.connect(project.db)
    row = conn.execute("SELECT * FROM maintenance_event WHERE event_id = 2").fetchone()
    conn.close()
    assert row == (2, "FAKE-001", "scheduled", "engine", 0, "2025-03-01T00:00:00Z", None)


def test_loading_twice_does_not_double_the_rows(project):
    project.run_clean()
    load.main()
    load.main()
    assert count(project.db, "flight") == 2  # flight 1 and the repaired filler flight 901


@pytest.mark.parametrize("bad_row", [
    "50,FAKE-777,2025-01-20T08:00:00Z,2025-01-20T09:00:00Z",  # unknown aircraft: needs foreign keys ON
    "50,FAKE-001,2025-01-20T09:00:00Z,2025-01-20T08:00:00Z",  # lands before takeoff: needs the CHECK
], ids=["orphan", "backwards"])
def test_failed_load_leaves_the_old_database_alone(project, bad_row):
    """A bad row is slipped in after cleaning, as if the cleaner had missed it."""
    project.run_clean()
    load.main()
    before = project.db.read_bytes()
    with open(project.clean / "flight.csv", "a", encoding="utf-8") as file:
        file.write(bad_row + "\n")
    with pytest.raises(sqlite3.IntegrityError):
        load.main()
    assert project.db.read_bytes() == before
    assert [p.name for p in project.db.parent.glob("*.db*")] == ["readiness.db"]  # no leftovers


def test_final_check_reports_an_orphan():
    """The last safety net: if foreign keys were ever off, check() must still notice."""
    conn = sqlite3.connect(":memory:")
    conn.executescript(load.SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("INSERT INTO flight VALUES (1, 'FAKE-777', '2025-01-20T08:00:00Z', '2025-01-20T09:00:00Z')")
    with pytest.raises(RuntimeError, match="FAKE-777|flight"):
        load.check(conn)
    conn.close()


def test_failed_first_load_creates_no_database(project):
    project.run_clean()
    (project.clean / "part_request.csv").unlink()
    with pytest.raises(SystemExit, match="part_request.csv"):
        load.main()
    assert not project.db.exists()


def test_same_seed_gives_identical_files(project, full_run):
    """A second run, in another folder, must match the first byte for byte."""
    generate.main()
    clean.main()
    load.main()
    for a, b in ((full_run.raw, project.raw), (full_run.clean, project.clean)):
        assert {p.name: p.read_bytes() for p in a.iterdir()} == {p.name: p.read_bytes() for p in b.iterdir()}
    assert full_run.db.read_bytes() == project.db.read_bytes()


def test_another_seed_gives_other_data(project, full_run, monkeypatch):
    """Guards the test above: it would pass if the seed were ignored."""
    monkeypatch.setattr(generate, "SEED", 1)
    generate.main()
    assert (project.raw / "flight.csv").read_bytes() != (full_run.raw / "flight.csv").read_bytes()
