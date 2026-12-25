"""Does the database itself refuse bad rows? No pipeline code is used here."""
import sqlite3

import pytest

from conftest import ROOT

T1, T2, T3 = "2025-01-01T08:00:00Z", "2025-01-01T09:00:00Z", "2025-01-01T10:00:00Z"
GOOD_ROWS = {
    "aircraft": dict(tail_number="FAKE-001", model="Pretend", joined_fleet_at=T1, left_fleet_at=None),
    "part": dict(part_number="FAKE-P001", part_name="Pretend pump", category="hydraulics"),
    "flight": dict(flight_id=1, tail_number="FAKE-001", took_off_at=T1, landed_at=T2),
    "maintenance_event": dict(event_id=1, tail_number="FAKE-001", maintenance_type="unscheduled",
                              reason="engine", is_grounding=1, started_at=T1, ended_at=None),
    "part_request": dict(request_id=1, event_id=1, part_number="FAKE-P001", quantity=1,
                         requested_at=T1, arrived_at=None, cancelled_at=None),
}


def insert(conn, table, **changes):
    row = {**GOOD_ROWS[table], **changes}
    marks = ", ".join("?" for _ in row)
    conn.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({marks})", list(row.values()))


@pytest.fixture
def db():
    """An in-memory database holding one good row per table."""
    conn = sqlite3.connect(":memory:")
    conn.executescript((ROOT / "sql" / "schema.sql").read_text(encoding="utf-8"))
    for table in GOOD_ROWS:
        insert(conn, table)
    yield conn
    conn.close()


# Each line: table, the change that makes a good row bad, words expected in the error.
# IDs are changed too where needed, so the row fails for the reason we mean.
BAD_ROWS = [
    ("aircraft", dict(tail_number="N12345"), "tail_number GLOB"),
    ("aircraft", dict(tail_number="fake-002"), "tail_number GLOB"),
    ("aircraft", dict(tail_number="FAKE-002", model="  "), "length(trim(model))"),
    ("aircraft", dict(tail_number="FAKE-002", left_fleet_at=T1), "left_fleet_at > joined_fleet_at"),
    ("aircraft", dict(tail_number="FAKE-002", joined_fleet_at=None), "NOT NULL"),
    ("part", dict(part_number="P-1", part_name="Other"), "part_number GLOB"),
    ("part", dict(part_number="FAKE-P002"), "UNIQUE constraint failed: part.part_name"),
    ("part", dict(part_number="FAKE-P002", part_name="Other", category="planned inspection"), "category IN"),
    ("flight", dict(flight_id=2, took_off_at=T2, landed_at=T2), "landed_at > took_off_at"),
    ("flight", dict(flight_id=2, landed_at=T3), "UNIQUE constraint failed: flight.tail_number"),
    ("flight", dict(flight_id=1, took_off_at=T2, landed_at=T3), "UNIQUE constraint failed: flight.flight_id"),
    ("flight", dict(flight_id=2, tail_number="FAKE-999"), "FOREIGN KEY"),
    ("maintenance_event", dict(event_id=2, tail_number="FAKE-999"), "FOREIGN KEY"),
    ("maintenance_event", dict(event_id=2, reason="gremlins"), "reason IN"),
    ("maintenance_event", dict(event_id=2, maintenance_type="Scheduled"), "maintenance_type IN"),
    ("maintenance_event", dict(event_id=2, is_grounding=2), "is_grounding IN"),
    ("maintenance_event", dict(event_id=2, is_grounding="yes"), "cannot store TEXT"),
    ("maintenance_event", dict(event_id=2, ended_at=T1), "ended_at > started_at"),
    ("maintenance_event", dict(event_id=2, reason="planned inspection"), "reason <> 'planned inspection'"),
    ("part_request", dict(request_id=2, event_id=99), "FOREIGN KEY"),
    ("part_request", dict(request_id=2, part_number="FAKE-P999"), "FOREIGN KEY"),
    ("part_request", dict(request_id=2, requested_at=T2, quantity=0), "quantity > 0"),
    ("part_request", dict(request_id=2, requested_at=T2, arrived_at=T1), "arrived_at >= requested_at"),
    ("part_request", dict(request_id=2, requested_at=T2, cancelled_at=T1), "cancelled_at >= requested_at"),
    ("part_request", dict(request_id=2, requested_at=T2, arrived_at=T3, cancelled_at=T3), "arrived_at IS NULL OR"),
    ("part_request", dict(request_id=2), "UNIQUE constraint failed: part_request.event_id"),
]


@pytest.mark.parametrize("table, change, expected_error", BAD_ROWS)
def test_database_refuses_bad_row(db, table, change, expected_error):
    with pytest.raises(sqlite3.IntegrityError) as error:
        insert(db, table, **change)
    assert expected_error in str(error.value)


TIME_COLUMNS = [("aircraft", "joined_fleet_at"), ("aircraft", "left_fleet_at"),
                ("flight", "took_off_at"), ("flight", "landed_at"),
                ("maintenance_event", "started_at"), ("maintenance_event", "ended_at"),
                ("part_request", "requested_at"), ("part_request", "arrived_at"),
                ("part_request", "cancelled_at")]


@pytest.mark.parametrize("table, column", TIME_COLUMNS)
@pytest.mark.parametrize("bad_time", ["2025-02-30T08:00:00Z", "2025-01-02 08:00:00", "2025-01-02T08:00Z", ""])
def test_every_time_column_refuses_bad_times(db, table, column, bad_time):
    with pytest.raises(sqlite3.IntegrityError) as error:
        insert(db, table, **{column: bad_time})
    assert f"{column} IS strftime" in str(error.value)


def test_foreign_keys_are_off_unless_switched_on(db):
    """Why load.py must run the PRAGMA: the same bad row is accepted without it."""
    db.commit()
    db.execute("PRAGMA foreign_keys = OFF")
    insert(db, "flight", flight_id=2, tail_number="FAKE-999")
    assert db.execute("SELECT COUNT(*) FROM flight").fetchone() == (2,)


@pytest.mark.parametrize("table, change", [
    ("maintenance_event", dict(event_id=2)),                              # overlapping, same reason
    ("maintenance_event", dict(event_id=2, started_at="2024-12-01T00:00:00Z")),  # before joining
    ("part_request", dict(request_id=2, requested_at="2024-12-31T00:00:00Z")),   # before the event
    ("part_request", dict(request_id=2, requested_at=T2, arrived_at=T2)),        # already on the shelf
])
def test_odd_but_valid_rows_are_accepted(db, table, change):
    insert(db, table, **change)  # must not raise
