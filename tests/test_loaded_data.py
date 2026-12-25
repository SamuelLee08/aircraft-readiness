"""Rules the database cannot enforce (docs/data-model.md), checked on a full pipeline run.

Each query looks for rule-breakers, so the right answer is always zero rows.
"""
import csv
import sqlite3

import pytest

from conftest import ROOT, common

MUST_FIND_NOTHING = {
    "rule 1: flights of one aircraft overlap": """
        SELECT a.flight_id, b.flight_id FROM flight a JOIN flight b
        ON a.tail_number = b.tail_number AND a.flight_id < b.flight_id
        AND a.took_off_at < b.landed_at AND b.took_off_at < a.landed_at""",
    "rule 2: flight during a grounding": """
        SELECT f.flight_id, e.event_id FROM flight f JOIN maintenance_event e
        ON e.tail_number = f.tail_number AND e.is_grounding = 1
        AND f.landed_at > e.started_at AND (e.ended_at IS NULL OR f.took_off_at < e.ended_at)""",
    "rule 3: flight outside time in fleet": """
        SELECT flight_id FROM flight JOIN aircraft USING (tail_number)
        WHERE took_off_at < joined_fleet_at OR landed_at > left_fleet_at""",
    "rule 4: same event under two IDs": """
        SELECT COUNT(*) FROM maintenance_event
        GROUP BY tail_number, maintenance_type, reason, is_grounding, started_at, ended_at
        HAVING COUNT(*) > 1""",
    "rule 5: time later than the as-of time": """
        SELECT t FROM (SELECT joined_fleet_at t FROM aircraft UNION ALL SELECT left_fleet_at FROM aircraft
        UNION ALL SELECT landed_at FROM flight UNION ALL SELECT started_at FROM maintenance_event
        UNION ALL SELECT ended_at FROM maintenance_event UNION ALL SELECT requested_at FROM part_request
        UNION ALL SELECT arrived_at FROM part_request UNION ALL SELECT cancelled_at FROM part_request)
        WHERE t > '2026-01-01T00:00:00Z'""",
    "foreign keys": "PRAGMA foreign_key_check",
}


@pytest.mark.parametrize("rule", MUST_FIND_NOTHING)
def test_cross_row_rule(loaded, rule):
    assert loaded.execute(MUST_FIND_NOTHING[rule]).fetchall() == []


def test_every_raw_row_is_either_loaded_or_rejected(full_run, loaded):
    """Counted here with the csv module, not with the cleaner's own total."""
    with open(full_run.clean / "rejected_rows.csv", newline="", encoding="utf-8") as file:
        rejected = [(r["source_table"], r["raw_line"]) for r in csv.DictReader(file)]
    assert len(set(rejected)) == len(rejected), "a row was rejected twice"
    for table in common.COLUMNS:
        with open(full_run.raw / f"{table}.csv", newline="", encoding="utf-8") as file:
            raw = len(list(csv.DictReader(file)))
        stored = loaded.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        assert stored + sum(t == table for t, _ in rejected) == raw, table


@pytest.mark.parametrize("what, query", [
    ("open grounding event", "SELECT 1 FROM maintenance_event WHERE ended_at IS NULL AND is_grounding = 1"),
    ("open work that does not ground", "SELECT 1 FROM maintenance_event WHERE ended_at IS NULL AND is_grounding = 0"),
    ("event begun before the aircraft joined", """SELECT 1 FROM maintenance_event JOIN aircraft USING (tail_number)
        WHERE started_at < joined_fleet_at"""),
    ("part arriving after its event ended", """SELECT 1 FROM part_request JOIN maintenance_event USING (event_id)
        WHERE arrived_at > ended_at"""),
    ("part requested before its event", """SELECT 1 FROM part_request JOIN maintenance_event USING (event_id)
        WHERE requested_at < started_at"""),
    ("cancelled request", "SELECT 1 FROM part_request WHERE cancelled_at IS NOT NULL"),
])
def test_valid_special_cases_survive_to_the_database(loaded, what, query):
    """Step 5's queries need these cases, so losing them would hide query mistakes."""
    assert loaded.execute(query).fetchone() == (1,), what


def test_project_database_matches_a_fresh_run(loaded):
    """data/readiness.db (opened read-only) holds what the current code produces."""
    real = sqlite3.connect(f"file:{ROOT / 'data' / 'readiness.db'}?mode=ro", uri=True)
    try:
        assert list(real.iterdump()) == list(loaded.iterdump())
    finally:
        real.close()
