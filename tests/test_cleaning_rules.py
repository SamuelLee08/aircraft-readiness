"""One small hand-made input per cleaning rule. Expected answers were worked out by hand."""
import pytest

import clean


# ---------------------------------- Repairs ----------------------------------

@pytest.mark.parametrize("messy, expected", [
    ("2025-03-04T08:00:00Z", "2025-03-04T08:00:00Z"),       # already right
    ("2025-03-04T08:00Z", "2025-03-04T08:00:00Z"),          # no seconds
    ("04 Mar 2025 08:00 UTC", "2025-03-04T08:00:00Z"),
    ("2025-03-04 08:00:00", "2025-03-04T08:00:00Z"),        # no zone: read as UTC
    ("2025-03-04T01:00:00+02:00", "2025-03-03T23:00:00Z"),  # 2 h ahead: UTC is the day before
    ("2025-03-04T20:30:00-05:30", "2025-03-05T02:00:00Z"),  # 5.5 h behind: UTC is the day after
])
def test_readable_times_become_utc(messy, expected):
    assert clean.fix_time(messy)[0] == expected


@pytest.mark.parametrize("messy, problem", [
    ("03/04/2025 08:00", "ambiguous_date"),
    ("2025-02-30T08:00:00Z", "unreadable_time"),
    ("2025-01-01T24:00:00Z", "unreadable_time"),
    ("tomorrow", "unreadable_time"),
    ("N/A", "unreadable_time"),
])
def test_uncertain_times_are_not_guessed(messy, problem):
    assert clean.fix_time(messy) == (None, None, problem)


def test_several_repairs_in_one_row(project):
    project.run_clean(maintenance_event=[
        "2,  fake-001 ,Scheduled,Planned   Inspection,YES,2025-03-01 08:00:00,2025-03-01T12:00:00+02:00"])
    assert project.rows("maintenance_event")[1] == {
        "event_id": "2", "tail_number": "FAKE-001", "maintenance_type": "scheduled",
        "reason": "planned inspection", "is_grounding": "1",
        "started_at": "2025-03-01T08:00:00Z", "ended_at": "2025-03-01T10:00:00Z"}
    repaired = {r["column"] for r in project.rows("repaired_cells") if r["source_table"] == "maintenance_event"}
    assert repaired == {"tail_number", "maintenance_type", "reason", "is_grounding", "started_at", "ended_at"}


@pytest.mark.parametrize("word, flag", [("yes", "1"), ("Y", "1"), ("TRUE", "1"),
                                        ("no", "0"), ("N", "0"), ("False", "0")])
def test_flag_words(project, word, flag):
    project.run_clean(maintenance_event=[f"2,FAKE-001,scheduled,engine,{word},2025-03-01T00:00:00Z,"])
    assert project.rows("maintenance_event")[1]["is_grounding"] == flag


def test_times_are_compared_after_conversion_to_utc(project):
    """09:00 to 10:30 looks fine, but 10:30+02:00 is 08:30 UTC, before takeoff."""
    project.run_clean(flight=["2,FAKE-001,2025-01-12T09:00:00Z,2025-01-12T10:30:00+02:00"])
    assert project.reasons("flight") == {"2": ["end_before_start"]}


# -------------------------------- Bad single rows --------------------------------

@pytest.mark.parametrize("table, row, reason", [
    ("flight", "2,FAKE-001,2025-01-12T08:00:00Z,", "missing_required_value"),
    ("flight", "2,FAKE-001,03/04/2025 08:00,2025-04-03T09:00:00Z", "ambiguous_date"),
    ("flight", "2,FAKE-001,2025-01-12T08:00:00Z,2025-01-12T08:00:00Z", "end_before_start"),
    ("flight", "2,FAKE-001,2025-12-31T23:00:00Z,2026-01-01T00:00:01Z", "time_after_as_of"),
    ("flight", "2,FAKE-777,2025-01-12T08:00:00Z,2025-01-12T09:00:00Z", "unknown_aircraft"),
    ("flight", "2,FAKE-001,2021-12-31T23:30:00Z,2022-01-01T00:30:00Z", "flight_outside_fleet_time"),
    ("flight", "2,FAKE-002,2025-05-31T23:30:00Z,2025-06-01T00:30:00Z", "flight_outside_fleet_time"),
    ("flight", "-2,FAKE-001,2025-01-12T08:00:00Z,2025-01-12T09:00:00Z", "invalid_id"),
    ("maintenance_event", "2,FAKE-001,scheduled,gremlins,1,2025-03-01T00:00:00Z,", "value_not_in_list"),
    ("maintenance_event", "2,FAKE-001,scheduled,engine,maybe,2025-03-01T00:00:00Z,", "value_not_in_list"),
    ("maintenance_event", "2,FAKE-001,unscheduled,planned inspection,1,2025-03-01T00:00:00Z,",
     "inspection_not_scheduled"),
    # An unreadable end must reject the row, not blank the cell: blank means "still open".
    ("maintenance_event", "2,FAKE-001,scheduled,engine,1,2025-03-01T00:00:00Z,soon", "unreadable_time"),
    ("part_request", "2,1,FAKE-P001,0,2025-02-01T05:00:00Z,,", "invalid_quantity"),
    ("part_request", "2,1,FAKE-P001,1.5,2025-02-01T05:00:00Z,,", "invalid_quantity"),
    ("part_request", "2,1,FAKE-P001,1,2025-02-01T05:00:00Z,2025-02-02T00:00:00Z,2025-02-02T00:00:00Z",
     "arrived_and_cancelled"),
    ("part_request", "2,1,FAKE-P001,1,2025-02-01T05:00:00Z,2025-02-01T04:00:00Z,", "end_before_start"),
    ("part_request", "2,1,FAKE-P001,1,2025-02-01T05:00:00Z,,2025-02-01T04:00:00Z", "end_before_start"),
    ("part_request", "2,77,FAKE-P001,1,2025-02-01T05:00:00Z,,", "unknown_event"),
    ("part_request", "2,1,FAKE-P777,1,2025-02-01T05:00:00Z,,", "unknown_part"),
])
def test_bad_row_is_rejected_and_its_neighbour_kept(project, table, row, reason):
    project.run_clean(**{table: [row]})
    assert project.reasons(table) == {row.split(",")[0]: [reason]}
    assert project.ids(table) == ["1"]


def test_row_with_several_problems_is_rejected_once(project):
    """Bad date, unknown aircraft and backwards times together: one entry, not three."""
    project.run_clean(flight=["2,FAKE-777,2025-02-30T08:00:00Z,2024-01-01T00:00:00Z"])
    assert project.reasons("flight") == {"2": ["unreadable_time"]}


# ---------------------------------- Boundaries ----------------------------------

@pytest.mark.parametrize("flight", [
    "2,FAKE-001,2025-01-31T23:00:00Z,2025-02-01T00:00:00Z",  # lands as the grounding starts
    "2,FAKE-001,2025-02-03T00:00:00Z,2025-02-03T01:00:00Z",  # leaves as it ends
    "2,FAKE-002,2025-02-02T00:00:00Z,2025-02-02T01:00:00Z",  # another aircraft is grounded
    "2,FAKE-001,2025-01-10T09:00:00Z,2025-01-10T10:00:00Z",  # leaves as flight 1 lands
    "2,FAKE-001,2022-01-01T00:00:00Z,2022-01-01T01:00:00Z",  # leaves as the aircraft joins
    "2,FAKE-002,2025-05-31T23:00:00Z,2025-06-01T00:00:00Z",  # lands as the aircraft leaves the fleet
    "2,FAKE-001,2025-12-31T23:00:00Z,2026-01-01T00:00:00Z",  # lands exactly at the as-of time
])
def test_touching_is_allowed(project, flight):
    project.run_clean(flight=[flight])
    assert project.ids("flight") == ["1", "2"]


# ---------------------------------- Repeats ----------------------------------

def test_exact_repeat_keeps_first_even_if_written_differently(project):
    project.run_clean(flight=["1,fake-001,2025-01-10 08:00:00,2025-01-10T11:00:00+02:00"])
    assert project.ids("flight") == ["1"]
    assert project.reasons("flight") == {"1": ["exact_duplicate_row"]}


def test_same_id_with_different_facts_rejects_every_copy(project):
    same = "2,FAKE-001,2025-01-12T08:00:00Z,2025-01-12T09:00:00Z"
    different = "2,FAKE-001,2025-01-12T08:00:00Z,2025-01-12T10:00:00Z"
    project.run_clean(flight=[same, same, different])
    assert project.ids("flight") == ["1"]
    assert project.reasons("flight") == {"2": ["conflicting_rows_same_id"] * 3}


def test_same_id_conflict_is_noticed_even_if_one_copy_is_also_broken(project):
    """FIXED: clean.py's policy is "Same ID, different facts: reject all copies". Bad rows were
    removed before IDs were compared, so the surviving copy looked as if it had no rival."""
    project.run_clean(flight=["2,FAKE-001,2025-01-12T08:00:00Z,2025-01-12T09:00:00Z",
                              "2,FAKE-002,2025-03-01T10:00:00Z,2025-03-01T09:00:00Z"])
    assert project.ids("flight") == ["1"]


@pytest.mark.parametrize("table, row_id, copy", [
    ("aircraft", "FAKE-001", " fake-001,Pretend  Teapot,2022-01-01T02:00:00+02:00,"),
    ("part", "FAKE-P001", "fake-p001, Pretend pump ,HYDRAULICS"),
    ("flight", "1", "1,FAKE-001,10 Jan 2025 08:00 UTC,2025-01-10T09:00Z"),
    ("maintenance_event", "1", "1,FAKE-001,Unscheduled,Hydraulics,YES,2025-02-01 00:00:00,2025-02-03T00:00Z"),
    ("part_request", "1", " 1 ,1,fake-p001,1,2025-02-01T03:00:00+02:00,2025-02-02 00:00:00,"),
], ids=lambda value: value if value in clean.COLUMNS else "")
def test_formatting_alone_is_never_an_id_conflict(project, table, row_id, copy):
    """Each copy states the same facts as the GOOD row, so one stays, and its children stay too."""
    project.run_clean(**{table: [copy]})
    as_written = copy.split(",")[0].strip()  # the log shows the ID as the raw file has it
    assert project.reasons(table) == {as_written: ["exact_duplicate_row"]}
    assert project.ids(table).count(row_id) == 1
    assert project.ids("part_request") == ["1"]  # needs its aircraft, event and part to survive


def test_conflict_is_noticed_even_if_the_id_is_written_differently(project):
    project.run_clean(aircraft=[" fake-001,Imaginary Kettle,2022-01-01T00:00:00Z,"])
    assert project.reasons("aircraft") == {"FAKE-001": ["conflicting_rows_same_id"],
                                           "fake-001": ["conflicting_rows_same_id"]}


def test_broken_copies_that_agree_keep_their_own_reason(project):
    """Both land before takeoff and state the same facts, so there is no conflict to report."""
    project.run_clean(flight=["2,FAKE-001,2025-01-12T09:00:00Z,2025-01-12T08:00:00Z",
                              "2,fake-001,2025-01-12 09:00:00,2025-01-12 08:00:00"])
    assert project.reasons("flight") == {"2": ["end_before_start"] * 2}


def test_duplicate_event_is_dropped_and_its_request_relinked(project):
    project.run_clean(
        maintenance_event=["9,FAKE-001,unscheduled,Hydraulics,yes,2025-02-01T00:00:00Z,2025-02-03T00:00:00Z"],
        part_request=["2,9,FAKE-P001,1,2025-02-01T06:00:00Z,,"])
    assert project.reasons("maintenance_event") == {"9": ["same_event_new_id"]}
    assert [r["event_id"] for r in project.rows("part_request")] == ["1", "1"]


def test_similar_but_different_events_both_survive(project):
    """Same start and reason but another end is a genuine second job (docs/data-model.md)."""
    project.run_clean(maintenance_event=[
        "2,FAKE-001,unscheduled,hydraulics,1,2025-02-01T00:00:00Z,2025-02-02T00:00:00Z"])
    assert project.ids("maintenance_event") == ["1", "2"]


def test_same_flight_and_same_request_under_new_ids(project):
    project.run_clean(flight=["2,FAKE-001,2025-01-10T08:00:00Z,2025-01-10T09:00:00Z"],
                      part_request=["2,1,FAKE-P001,1,2025-02-01T01:00:00Z,2025-02-02T00:00:00Z,"])
    assert project.reasons("flight") == {"2": ["same_flight_new_id"]}
    assert project.reasons("part_request") == {"2": ["same_request_new_id"]}


def test_two_versions_of_one_request_reject_both(project):
    project.run_clean(part_request=["2,1,FAKE-P001,3,2025-02-01T01:00:00Z,2025-02-02T00:00:00Z,"])
    assert project.reasons("part_request") == {"1": ["conflicting_requests"], "2": ["conflicting_requests"]}


def test_one_part_name_with_two_numbers_rejects_both(project):
    project.run_clean(part=["FAKE-P002,Pretend pump,engine"])
    assert set(project.reasons("part")) == {"FAKE-P001", "FAKE-P002"}


# ------------------------------- Rows against rows -------------------------------

def test_flight_during_grounding_is_rejected_and_event_kept(project):
    project.run_clean(flight=["2,FAKE-001,2025-01-31T23:30:00Z,2025-02-01T00:30:00Z",
                              "3,FAKE-001,2025-02-02T08:00:00Z,2025-02-02T09:00:00Z"])
    assert project.reasons("flight") == {"2": ["flight_during_grounding"], "3": ["flight_during_grounding"]}
    assert project.ids("maintenance_event") == ["1"]


def test_non_grounding_event_does_not_block_flights(project):
    project.run_clean(maintenance_event=["2,FAKE-001,scheduled,avionics,0,2025-03-01T00:00:00Z,"],
                      flight=["2,FAKE-001,2025-03-05T08:00:00Z,2025-03-05T09:00:00Z"])
    assert project.ids("flight") == ["1", "2"]


def test_long_flight_clashes_with_every_flight_inside_it(project):
    """2 and 4 both fall inside 3, though they do not touch each other. 5 is clear."""
    project.run_clean(flight=["2,FAKE-001,2025-01-12T09:00:00Z,2025-01-12T10:00:00Z",
                              "3,FAKE-001,2025-01-12T08:00:00Z,2025-01-12T14:00:00Z",
                              "4,FAKE-001,2025-01-12T12:00:00Z,2025-01-12T13:00:00Z",
                              "5,FAKE-001,2025-01-12T14:00:00Z,2025-01-12T15:00:00Z"])
    assert set(project.reasons("flight")) == {"2", "3", "4"}


def test_rejected_flight_does_not_drag_down_its_neighbour(project):
    """Flight 3 is rejected for the grounding first, so flight 2 overlaps nothing that is left."""
    project.run_clean(flight=["2,FAKE-001,2025-01-31T22:00:00Z,2025-01-31T23:30:00Z",
                              "3,FAKE-001,2025-01-31T23:00:00Z,2025-02-01T01:00:00Z"])
    assert project.ids("flight") == ["1", "2"]


def test_children_follow_a_rejected_parent(project):
    """Aircraft 3 has no join date, so its event goes, and so does that event's request."""
    project.run_clean(aircraft=["FAKE-003,Pretend Teapot,,"],
                      maintenance_event=["2,FAKE-003,scheduled,engine,1,2025-03-01T00:00:00Z,"],
                      flight=["2,FAKE-003,2025-01-12T08:00:00Z,2025-01-12T09:00:00Z"],
                      part_request=["2,2,FAKE-P001,1,2025-03-01T01:00:00Z,,"])
    assert project.reasons("maintenance_event") == {"2": ["aircraft_rejected"]}
    assert project.reasons("flight") == {"2": ["aircraft_rejected"]}
    assert project.reasons("part_request") == {"2": ["event_rejected"]}


def test_odd_but_valid_rows_are_left_alone(project):
    """The three cases docs/data-model.md says must not be "fixed"."""
    project.run_clean(
        maintenance_event=["2,FAKE-001,scheduled,engine,1,2025-02-02T00:00:00Z,2025-02-04T00:00:00Z",
                           "3,FAKE-001,scheduled,engine,1,2021-12-30T00:00:00Z,2022-01-02T00:00:00Z"],
        part_request=["2,1,FAKE-P001,1,2025-01-20T00:00:00Z,2025-02-20T00:00:00Z,"])
    assert project.ids("maintenance_event") == ["1", "2", "3"]
    assert project.ids("part_request") == ["1", "2"]
