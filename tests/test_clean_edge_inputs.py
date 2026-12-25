"""Inputs that generate.py never makes, but real files could contain.

Tests marked FIXED once failed because of a bug; they now stop it coming back.
Tests marked FIXED once failed because of a real bug, and now guard against its return.
"""
import pytest

import clean
import load
from conftest import GOOD


def test_cleaner_accepts_data_with_nothing_wrong(project):
    """FIXED: with nothing to repair or reject, summarise() crashed. Clean input is the best case."""
    project.run_clean(filler=False)
    assert project.ids("flight") == ["1"]
    assert project.rows("warnings") == []


@pytest.mark.parametrize("empty", [["part_request"], ["flight"], ["maintenance_event", "part_request"]],
                         ids=lambda tables: "+".join(tables))
def test_cleaner_accepts_a_table_with_only_a_header(project, empty):
    """FIXED: a table with no rows is legal (a fleet with no part requests), but the cleaner crashed."""
    rows = {f"only_{table}": [] for table in empty}
    # Aircraft rows give the cleaner one repair and one rejection, to keep this apart from the test above.
    project.run_clean(filler=False, aircraft=[" FAKE-003,Pretend,2022-01-01T00:00:00Z,", "FAKE-004,Pretend,,"],
                      **rows)
    for table in empty:
        assert project.ids(table) == []


@pytest.mark.parametrize("table, row", [
    ("aircraft", "FAKE-003,Pretend Teapot,0202-01-01T00:00:00Z,"),  # year typed wrongly
    ("aircraft", "FAKE-٠٠٣,Pretend Teapot,2022-01-01T00:00:00Z,"),  # digits from another alphabet
    ("flight", "99999999999999999999,FAKE-001,2025-01-12T08:00:00Z,2025-01-12T09:00:00Z"),
], ids=["year-0202", "non-ascii-digits", "id-too-big"])
def test_one_bad_row_never_blocks_the_whole_load(project, table, row):
    """FIXED: clean.py promises "rows the database will accept", but these passed and the load failed."""
    project.run_clean(**{table: [row]})
    load.main()
    assert project.db.exists()


def test_time_at_the_edge_of_the_calendar_is_a_problem_not_a_crash():
    """FIXED: converting year 1 to UTC gives year 0, which Python cannot hold."""
    assert clean.fix_time("0001-01-01T00:00:00+02:00") == (None, None, "unreadable_time")


def test_raw_line_is_still_right_after_a_blank_line(project):
    """FIXED: line 1 header, 2 flight 1, 3 blank, 4 flight 902. The log said line 3."""
    project.run_clean(filler=False, only_flight=[
        GOOD["flight"][0], "", "902,FAKE-999,2025-01-11T08:00:00Z,2025-01-11T09:00:00Z"],
        aircraft=[" FAKE-003,Pretend,2022-01-01T00:00:00Z,"])
    lines = {r["row_id"]: r["raw_line"] for r in project.rows("rejected_rows")}
    assert lines["902"] == "4"  # whether the blank line itself is logged is left open


def test_blank_line_before_the_header_is_handled_or_explained(project):
    """FIXED (this test once failed): this used to work. Since blank lines are kept, the blank line is taken for the header
    and the cleaner stops with a TypeError that names no file. Cleaning normally is fine, and so
    is stopping with a message that says which file is wrong."""
    project.write_raw()
    path = project.raw / "flight.csv"
    path.write_text("\n" + path.read_text(encoding="utf-8"), encoding="utf-8")
    try:
        clean.main()
    except SystemExit as stop:
        assert "flight" in str(stop)
    else:
        assert project.ids("flight") == ["1"]


# --------------------------------- Year limits ---------------------------------

@pytest.mark.parametrize("text, expected", [
    ("1950-01-01T00:00:00Z", "1950-01-01T00:00:00Z"),  # the first moment allowed
    ("1949-12-31T23:59:59Z", None),                    # one second earlier
    ("31 Dec 1949 23:59 UTC", None),                   # the limit covers every format
    ("0202-01-01T00:00:00Z", None),
    ("0000-01-01T00:00:00Z", None),
    ("9999-12-31T23:00:00-05:00", None),               # becomes year 10000 in UTC
])
def test_year_limits(text, expected):
    time, _, problem = clean.fix_time(text)
    assert (time, problem) == (expected, None if expected else "unreadable_time")


def test_optional_time_before_the_limit_rejects_the_row(project):
    """Blanking the cell instead would wrongly say the aircraft is still in the fleet."""
    project.run_clean(aircraft=["FAKE-003,Pretend Teapot,1950-01-01T00:00:00Z,",
                                "FAKE-004,Pretend Teapot,1950-01-01T00:00:00Z,1949-12-31T23:59:59Z"])
    assert project.ids("aircraft") == ["FAKE-001", "FAKE-002", "FAKE-003"]
    assert project.reasons("aircraft") == {"FAKE-004": ["unreadable_time"]}


def test_year_after_the_as_of_time_is_rejected(project):
    project.run_clean(flight=["2,FAKE-001,2205-01-12T08:00:00Z,2205-01-12T09:00:00Z"])
    assert project.reasons("flight") == {"2": ["time_after_as_of"]}
