"""The five questions in sql/queries/, asked of tiny databases whose answers fit on paper.

Expected answers come from docs/domain-notes.md section 2 and were worked out by hand; the
sums are in the comments. The period is 2025: 365 days = 8,760 hours.
Tests marked FIXED once failed because of a real bug, and now guard against its return.
"""
import sqlite3

import pytest

from conftest import ROOT


def at(text):
    """'2025-03-01' or '2025-03-01 06' (6 o'clock) -> '2025-03-01T06:00:00Z'. None stays None."""
    if text is None:
        return None
    day, _, hour = text.partition(" ")
    return f"{day}T{hour or '00'}:00:00Z"


def aircraft(number=1, joined="2020-01-01", left=None):
    return (f"FAKE-{number:03}", "Pretend Teapot", at(joined), at(left))


def grounding(start, end, reason="engine", kind="unscheduled", tail=1, grounds=1):
    return (f"FAKE-{tail:03}", kind, reason, grounds, at(start), at(end))


def request(asked, arrived=None, cancelled=None, event=1, part=1, quantity=1):
    return (event, f"FAKE-P{part:03}", quantity, at(asked), at(arrived), at(cancelled))


def ask(number, events=(), requests=(), flights=(), fleet=None):
    """Build a database in memory from the real schema, run one query, return rows as dicts.

    Events, requests and flights are numbered 1, 2, 3... in the order given.
    """
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript((ROOT / "sql" / "schema.sql").read_text(encoding="utf-8"))
        conn.executemany("INSERT INTO aircraft VALUES (?,?,?,?)", fleet or [aircraft()])
        conn.executemany("INSERT INTO part VALUES (?,?,?)",
                         [("FAKE-P001", "Pretend pump", "hydraulics"), ("FAKE-P002", "Pretend fan", "engine")])
        conn.executemany("INSERT INTO maintenance_event VALUES (?,?,?,?,?,?,?)",
                         [(i, *row) for i, row in enumerate(events, 1)])
        conn.executemany("INSERT INTO part_request VALUES (?,?,?,?,?,?,?)",
                         [(i, *row) for i, row in enumerate(requests, 1)])
        conn.executemany("INSERT INTO flight VALUES (?,?,?,?)",
                         [(i, "FAKE-001", at(start), at(end)) for i, (start, end) in enumerate(flights, 1)])
        path, = (ROOT / "sql" / "queries").glob(f"{number:02}_*.sql")
        return [dict(row) for row in conn.execute(path.read_text(encoding="utf-8"))]
    finally:
        conn.close()


def pick(row, *names):
    return tuple(row[name] for name in names)


# The worked example in domain-notes.md: 48 hours each, 72 merged, one episode.
OVERLAP = [grounding("2025-01-01", "2025-01-03", "engine"), grounding("2025-01-02", "2025-01-04", "hydraulics")]

# name: (events, fleet, episodes, downtime hours)
SPANS = {
    "none": ([], None, 0, 0),
    "overlapping": (OVERLAP, None, 1, 72),
    "touching": ([grounding("2025-03-01", "2025-03-02"), grounding("2025-03-02", "2025-03-03")], None, 1, 48),
    "an hour apart": ([grounding("2025-03-01", "2025-03-02"), grounding("2025-03-02 01", "2025-03-03 01")],
                      None, 2, 48),
    # The third starts after the second ends, but the first (ten days) still covers it.
    "inside a longer one": ([grounding("2025-03-01", "2025-03-11"), grounding("2025-03-02", "2025-03-03"),
                             grounding("2025-03-05", "2025-03-06"), grounding("2025-03-10", "2025-03-12")],
                            None, 1, 264),
    "begun before the period": ([grounding("2024-12-30", "2025-01-02")], None, 0, 24),
    # One span from 30 December to 3 January. Its true start is outside, so merging comes first.
    "carried over, then extended": ([grounding("2024-12-30", "2025-01-02"), grounding("2025-01-01", "2025-01-03")],
                                    None, 0, 48),
    "begun as the period begins": ([grounding("2025-01-01", "2025-01-02")], None, 1, 24),
    "open": ([grounding("2025-12-30", None)], None, 1, 48),
    "open, begun before the period": ([grounding("2024-12-30", None)], None, 0, 8760),
    "ending after the period": ([grounding("2025-12-31 12", "2026-01-05")], None, 1, 12),
    "wholly before": ([grounding("2024-12-30", "2025-01-01")], None, 0, 0),
    "wholly after": ([grounding("2026-01-01", "2026-01-02")], None, 0, 0),
    "long before": ([grounding("2024-05-01", "2024-05-03")], None, 0, 0),
    "long after": ([grounding("2026-05-01", "2026-05-03")], None, 0, 0),
    "not grounding": ([grounding("2025-03-01", "2025-03-05", grounds=0)], None, 0, 0),
    # Down 29 June to 3 July, in the fleet only from 1 July: 2 of the 4 days count.
    "joined mid-event": ([grounding("2025-06-29", "2025-07-03")], [aircraft(joined="2025-07-01")], 1, 48),
    # Never closed, but the aircraft left on 1 July.
    "left mid-event": ([grounding("2025-06-29", None)], [aircraft(left="2025-07-01")], 1, 48),
}
# Hours in the fleet. January to June is 181 days (4,344 h); July to December is 184 (4,416 h).
FLEET_HOURS = {"joined mid-event": 4416, "left mid-event": 4344}


# --------------------------- Question 1: fleet readiness ---------------------------

@pytest.mark.parametrize("name", SPANS)
def test_downtime_and_readiness(name):
    events, fleet, _, hours = SPANS[name]
    in_fleet = FLEET_HOURS.get(name, 8760)
    answer, = ask(1, events, fleet=fleet)
    assert pick(answer, "aircraft", "in_fleet_hours", "downtime_hours") == (1, in_fleet, hours)
    assert answer["readiness_percent"] == pytest.approx(100 * (in_fleet - hours) / in_fleet, abs=0.0051)


def test_fleet_rate_adds_hours_before_dividing():
    """Aircraft 2 joins for the last day and is down for all of it. 24 of 8,760 + 24 hours are
    lost: 99.73%. Averaging the two percentages would give 50%."""
    answer, = ask(1, [grounding("2025-12-31", None, tail=2)], fleet=[aircraft(1), aircraft(2, joined="2025-12-31")])
    assert answer == {"aircraft": 2, "in_fleet_hours": 8784, "downtime_hours": 24, "readiness_percent": 99.73}


def test_events_of_different_aircraft_are_not_merged():
    answer, = ask(1, [grounding("2025-03-01", "2025-03-02", tail=1), grounding("2025-03-01", "2025-03-02", tail=2)],
                  fleet=[aircraft(1), aircraft(2)])
    assert answer["downtime_hours"] == 48


def test_aircraft_outside_the_period_do_not_count():
    """One left as the period began, the other joined as it ended."""
    answer, = ask(1, fleet=[aircraft(1), aircraft(2, left="2025-01-01"), aircraft(3, joined="2026-01-01")])
    assert pick(answer, "aircraft", "in_fleet_hours") == (1, 8760)


# --------------------------- Question 2: down most often ---------------------------

@pytest.mark.parametrize("name", SPANS)
def test_episodes_and_downtime(name):
    events, fleet, episodes, hours = SPANS[name]
    answer, = ask(2, events, fleet=fleet)
    assert pick(answer, "episodes", "downtime_hours") == (episodes, hours)
    in_fleet = FLEET_HOURS.get(name, 8760)
    assert answer["readiness_percent"] == pytest.approx(100 * (in_fleet - hours) / in_fleet, abs=0.051)


def test_ranked_by_episodes_not_hours():
    """1 is down once for 240 hours, 2 twice for 24, 3 never, and 4 twice for 48 (so ahead of 2)."""
    events = [grounding("2025-03-01", "2025-03-11", tail=1),
              grounding("2025-03-01", "2025-03-01 12", tail=2), grounding("2025-04-01", "2025-04-01 12", tail=2),
              grounding("2025-03-01", "2025-03-02", tail=4), grounding("2025-04-01", "2025-04-02", tail=4)]
    answer = ask(2, events, fleet=[aircraft(n) for n in (1, 2, 3, 4)])
    assert [pick(r, "tail_number", "episodes", "downtime_hours") for r in answer] == [
        ("FAKE-004", 2, 48), ("FAKE-002", 2, 24), ("FAKE-001", 1, 240), ("FAKE-003", 0, 0)]


def test_main_cause_and_main_breakdown():
    """Inspection 72 h; engine 10 + 10 = 20 h; hydraulics 15 h, though it is the longest breakdown."""
    answer, = ask(2, [grounding("2025-03-01", "2025-03-04", "planned inspection", "scheduled"),
                      grounding("2025-04-01", "2025-04-01 10", "engine"),
                      grounding("2025-05-01", "2025-05-01 10", "engine"),
                      grounding("2025-06-01", "2025-06-01 15", "hydraulics")])
    assert pick(answer, "main_cause", "main_cause_hours") == ("planned inspection", 72)
    assert pick(answer, "main_breakdown", "main_breakdown_hours") == ("engine", 20)


def test_scheduled_work_alone_gives_no_breakdown():
    answer, = ask(2, [grounding("2025-03-01", "2025-03-02", "structure", "scheduled")])
    assert pick(answer, "main_cause", "main_breakdown", "main_breakdown_hours") == ("structure", None, None)


def test_aircraft_not_down_in_the_period_has_no_cause():
    """FIXED (this test once failed): the aircraft was fixed during 2024 and never down in 2025, yet the query names
    "engine" as its main cause and main breakdown, with 0.0 hours."""
    answer, = ask(2, [grounding("2024-05-01", "2024-05-03", "engine")])
    assert pick(answer, "episodes", "downtime_hours") == (0, 0)
    assert pick(answer, "main_cause", "main_breakdown") == (None, None)


# --------------------------- Question 3: downtime by reason ---------------------------

@pytest.mark.parametrize("name", SPANS)
def test_hours_of_one_event_by_reason(name):
    """With a single event nothing can overlap, so its clipped hours equal the downtime."""
    events, fleet, _, hours = SPANS[name]
    if len(events) > 1:
        # Not merged: add up each event's own hours, all inside 2025 except where noted.
        hours = {"overlapping": 96, "touching": 48, "an hour apart": 48,
                 "inside a longer one": 240 + 24 + 24 + 48,
                 "carried over, then extended": 24 + 48}[name]  # 30 December: only 1 January counts
    assert sum(row["grounded_hours"] for row in ask(3, events, fleet=fleet)) == hours


def test_overlapping_reasons_each_get_their_full_hours():
    rows = {r["reason"]: pick(r, "groundings", "grounded_hours", "percent_of_hours") for r in ask(3, OVERLAP)}
    assert rows == {"engine": (1, 48, 50), "hydraulics": (1, 48, 50)}


@pytest.mark.parametrize("name", ["wholly before", "wholly after", "long before", "long after", "not grounding"])
def test_events_with_no_hours_in_the_period_are_not_listed(name):
    """Counting them would lower the average hours without adding any."""
    assert ask(3, SPANS[name][0]) == []


def test_planned_and_surprise_work_are_kept_apart():
    """Surprise: 10 + 20 = 30 h, average 15. Planned: 10 h. Shares: 75% and 25%."""
    answer = ask(3, [grounding("2025-03-01", "2025-03-01 10", "structure"),
                     grounding("2025-04-01", "2025-04-01 20", "structure"),
                     grounding("2025-05-01", "2025-05-01 10", "structure", "scheduled")])
    assert [tuple(r.values()) for r in answer] == [("unscheduled", "structure", 2, 30, 15, 75),
                                                   ("scheduled", "structure", 1, 10, 10, 25)]


# --------------------------- Question 4: parts delay ---------------------------

DOWN_10_TO_14_MARCH = grounding("2025-03-10", "2025-03-14")

# name: (event, request, hours of delay)
WAITS = {
    "arrives": (DOWN_10_TO_14_MARCH, request("2025-03-11", "2025-03-12"), 24),
    "on the shelf": (DOWN_10_TO_14_MARCH, request("2025-03-11", "2025-03-11"), 0),
    "asked for before the event": (DOWN_10_TO_14_MARCH, request("2025-03-01", "2025-03-12"), 48),
    "arrives before the event": (DOWN_10_TO_14_MARCH, request("2025-03-01", "2025-03-05"), 0),
    "arrives after the event": (DOWN_10_TO_14_MARCH, request("2025-03-13", "2025-03-20"), 24),
    "asked for after the event": (DOWN_10_TO_14_MARCH, request("2025-03-16", "2025-03-20"), 0),
    "never arrives": (DOWN_10_TO_14_MARCH, request("2025-03-11"), 72),
    "never arrives, event open": (grounding("2025-12-29", None), request("2025-12-30"), 48),
    "cancelled": (DOWN_10_TO_14_MARCH, request("2025-03-11", cancelled="2025-03-11 06"), 6),
    "cancelled after the event": (DOWN_10_TO_14_MARCH, request("2025-03-11", cancelled="2025-03-30"), 72),
    "begun before the period": (grounding("2024-12-30", "2025-01-03"), request("2024-12-31", "2025-01-02"), 24),
    "ends after the period": (grounding("2025-12-31", "2026-01-05"), request("2025-12-31 06", "2026-01-03"), 18),
}


@pytest.mark.parametrize("name", WAITS)
def test_delay_of_one_request(name):
    event, one_request, hours = WAITS[name]
    answer, = ask(4, [event], [one_request])
    assert pick(answer, "requests", "requests_that_waited", "total_delay_hours") == (1, int(hours > 0), hours)


def test_two_parts_awaited_at_once_each_get_their_full_wait():
    answer = ask(4, [DOWN_10_TO_14_MARCH], [request("2025-03-10 02", "2025-03-10 12", part=1),
                                            request("2025-03-10 08", "2025-03-10 20", part=2)])
    assert {r["part_number"]: r["total_delay_hours"] for r in answer} == {"FAKE-P001": 10, "FAKE-P002": 12}


def test_parts_are_totalled_and_ranked():
    """Part 1: 24 + 6 + 0 = 30 h over 3 requests. Part 2: 48 h, so it comes first.
    Asking for 9 of a part is still one wait."""
    answer = ask(4, [DOWN_10_TO_14_MARCH], [request("2025-03-10", "2025-03-11", part=1, quantity=9),
                                            request("2025-03-12", "2025-03-12 06", part=1),
                                            request("2025-03-13", "2025-03-13", part=1),
                                            request("2025-03-10", "2025-03-12", part=2)])
    numbers = ("part_number", "requests", "requests_that_waited", "total_delay_hours",
               "average_delay_hours", "longest_delay_hours")
    assert [pick(r, *numbers) for r in answer] == [("FAKE-P002", 1, 1, 48, 48, 48), ("FAKE-P001", 3, 2, 30, 10, 24)]


def test_work_that_does_not_ground_causes_no_delay():
    assert ask(4, [grounding("2025-03-10", "2025-03-14", grounds=0)], [request("2025-03-11", "2025-03-12")]) == []


# --------------------------- Question 5: MTTR and mean time between unscheduled groundings ---------------------------

def test_mttr_example_from_the_domain_notes():
    """Jobs of 40, 6 and 8 hours; the first waits 30. (10 + 6 + 8) / 3 = 8. With the wait: 54 / 3 = 18."""
    answer, = ask(5, [grounding("2025-03-01", "2025-03-02 16"), grounding("2025-04-01", "2025-04-01 06"),
                      grounding("2025-05-01", "2025-05-01 08")], [request("2025-03-01 02", "2025-03-02 08")])
    assert pick(answer, "repairs_finished", "mttr_hours", "average_hours_down", "average_parts_wait") == (3, 8, 18, 10)


@pytest.mark.parametrize("requests, waited", [
    # 02:00-12:00 and 08:00-20:00 make one wait, 02:00-20:00.
    ([request("2025-03-10 02", "2025-03-10 12"), request("2025-03-10 08", "2025-03-10 20", part=2)], 18),
    # Two short waits inside a long one add nothing.
    ([request("2025-03-10 02", "2025-03-10 20"), request("2025-03-10 04", "2025-03-10 06", part=2),
      request("2025-03-10 10", "2025-03-10 12", part=2)], 18),
    ([request("2025-03-10 02", "2025-03-10 05"), request("2025-03-10 05", "2025-03-10 08", part=2)], 6),  # touching
    ([request("2025-03-10 02", "2025-03-10 05"), request("2025-03-10 07", "2025-03-10 08", part=2)], 4),  # apart
], ids=["overlapping", "inside", "touching", "apart"])
def test_waits_are_merged_before_leaving_them_out(requests, waited):
    answer, = ask(5, [DOWN_10_TO_14_MARCH], requests)  # 96 hours down
    assert pick(answer, "mttr_hours", "average_hours_down", "average_parts_wait") == (96 - waited, 96, waited)


@pytest.mark.parametrize("name", [n for n, (event, _, _) in WAITS.items() if event is DOWN_10_TO_14_MARCH])
def test_repair_time_leaves_out_only_the_wait_inside_the_event(name):
    event, one_request, waited = WAITS[name]
    answer, = ask(5, [event], [one_request])
    assert answer["mttr_hours"] == 96 - waited


def test_repair_begun_before_the_period_counts_in_full_but_is_not_a_new_grounding():
    """30 December to 2 January is 72 hours, with a wait from 31 December to 1 January of 24."""
    answer, = ask(5, [grounding("2024-12-30", "2025-01-02")], [request("2024-12-31", "2025-01-01")])
    assert pick(answer, "repairs_finished", "average_hours_down", "mttr_hours") == (1, 72, 48)
    assert pick(answer, "unscheduled_groundings", "flight_hours_between_groundings") == (0, None)


@pytest.mark.parametrize("end", [None, "2026-01-01", "2026-01-05"], ids=["open", "at-period-end", "after"])
def test_unfinished_repair_is_a_grounding_but_has_no_repair_time(end):
    answer, = ask(5, [grounding("2025-12-30", end), grounding("2025-03-01", "2025-03-01 08")])
    assert pick(answer, "repairs_finished", "mttr_hours", "unscheduled_groundings") == (1, 8, 2)


def test_only_unscheduled_groundings_count():
    """10 flight hours / 1 = 10. The scheduled job and the non-grounding fault are left out."""
    answer, = ask(5, [grounding("2025-03-01", "2025-03-01 08"),
                      grounding("2025-04-01", "2025-04-05", "engine", "scheduled"),
                      grounding("2025-05-01", "2025-05-05", "avionics", grounds=0)],
                  flights=[("2025-02-01 00", "2025-02-01 10")])
    assert answer == {"repairs_finished": 1, "mttr_hours": 8, "average_hours_down": 8, "average_parts_wait": 0,
                      "unscheduled_groundings": 1, "flight_hours": 10, "flight_hours_between_groundings": 10}


def test_flight_hours_belong_to_the_period_of_takeoff():
    """The first left in 2024 and is ignored. 3 + 2 = 5 hours, all of the last one included."""
    answer, = ask(5, [grounding("2025-03-01", "2025-03-02")],
                  flights=[("2024-12-31 23", "2025-01-01 01"), ("2025-01-01 02", "2025-01-01 05"),
                           ("2025-12-31 23", "2026-01-01 01"), ("2026-01-01 02", "2026-01-01 03")])
    assert pick(answer, "flight_hours", "flight_hours_between_groundings") == (5, 5)


def test_no_unscheduled_groundings_is_blank_not_zero():
    """Zero hours between breakdowns would mean the worst possible fleet, not the best."""
    answer, = ask(5, flights=[("2025-02-01 00", "2025-02-01 10")])
    assert pick(answer, "repairs_finished", "unscheduled_groundings", "flight_hours") == (0, 0, 10)
    assert pick(answer, "mttr_hours", "flight_hours_between_groundings") == (None, None)


def test_no_flights_is_zero_hours_not_blank():
    """FIXED (this test once failed): with one grounding and no flights, hours flown are 0 and mean time between unscheduled groundings is 0 / 1 = 0.
    The query gives blanks, because SUM over no rows is NULL."""
    answer, = ask(5, [grounding("2025-03-01", "2025-03-02")])
    assert answer["unscheduled_groundings"] == 1
    assert pick(answer, "flight_hours", "flight_hours_between_groundings") == (0, 0)
