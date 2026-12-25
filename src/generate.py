"""Stage 1: invent a year of fleet data, then damage it on purpose.

Writes data/raw/<table>.csv and data/raw/injected_mess.json (the answer key).
Everything here is made up. Two steps:
  1. simulate_*  builds believable, correct data.
  2. damage_*    adds known mess and labels each damaged row in row["_mess"].
"""
import json
import random
import re
from datetime import timedelta

from common import AS_OF, COLUMNS, RAW_DIR, to_text, to_time, write_csv

# ======================= SETTINGS: change the story here =======================
SEED = 2025
YEAR_START = "2025-01-01T00:00:00Z"

# tail number, invented model, joined, left ("" = still in the fleet)
AIRCRAFT = [
    ("FAKE-001", "Fictional Teapot 100", "2022-03-01T00:00:00Z", ""),
    ("FAKE-002", "Fictional Teapot 100", "2022-03-01T00:00:00Z", ""),
    ("FAKE-003", "Fictional Teapot 100", "2022-09-15T00:00:00Z", ""),
    ("FAKE-004", "Fictional Teapot 100", "2021-05-10T00:00:00Z", ""),
    ("FAKE-005", "Pretend Pickle 20", "2023-01-20T00:00:00Z", ""),
    ("FAKE-006", "Pretend Pickle 20", "2023-01-20T00:00:00Z", ""),
    ("FAKE-007", "Pretend Pickle 20", "2023-06-05T00:00:00Z", ""),
    ("FAKE-008", "Pretend Pickle 20", "2023-11-01T00:00:00Z", ""),
    ("FAKE-009", "Imaginary Marmalade 7", "2020-08-01T00:00:00Z", ""),
    ("FAKE-010", "Imaginary Marmalade 7", "2024-02-12T00:00:00Z", ""),
    ("FAKE-011", "Imaginary Marmalade 7", "2020-08-01T00:00:00Z", "2025-10-31T00:00:00Z"),
    ("FAKE-012", "Imaginary Marmalade 7", "2025-07-01T00:00:00Z", ""),  # joins mid-year
]

# PATTERN 1: three aircraft break down more often than the rest.
NORMAL_BREAKDOWNS_PER_YEAR = 8
LESS_RELIABLE_AIRCRAFT = {"FAKE-004": 18, "FAKE-009": 16, "FAKE-007": 13}

# PATTERN 2: some part types are slow to arrive.
# part number, invented name, category, typical (median) wait in hours
PARTS = [
    ("FAKE-P001", "Pretend fuel squirter", "engine", 40),
    ("FAKE-P002", "Pretend turbine whisk", "engine", 150),      # slow
    ("FAKE-P003", "Pretend squeeze pump", "hydraulics", 110),   # slow
    ("FAKE-P004", "Pretend bendy hose", "hydraulics", 14),
    ("FAKE-P005", "Pretend spark box", "electrical", 24),
    ("FAKE-P006", "Pretend battery brick", "electrical", 18),
    ("FAKE-P007", "Pretend wheel hugger", "landing gear", 30),
    ("FAKE-P008", "Pretend leg spring", "landing gear", 95),    # slow
    ("FAKE-P009", "Pretend sky screen", "avionics", 48),
    ("FAKE-P010", "Pretend chatter radio", "avionics", 26),
    ("FAKE-P011", "Pretend panel patch", "structure", 20),
    ("FAKE-P012", "Pretend hinge plate", "structure", 36),
]
PART_ALREADY_ON_SHELF_CHANCE = 0.25   # arrives the moment it is requested
PART_CANCELLED_AND_REORDERED_CHANCE = 0.10

# PATTERN 3: some systems fail more than others (bigger = more often).
BREAKDOWN_REASON_WEIGHTS = {"engine": 20, "hydraulics": 25, "electrical": 15,
                            "landing gear": 15, "avionics": 18, "structure": 7}
TYPICAL_REPAIR_HOURS = {"engine": 20, "hydraulics": 10, "electrical": 7,
                        "landing gear": 12, "avionics": 5, "structure": 16}
BREAKDOWN_GROUNDS_AIRCRAFT_CHANCE = 0.75
BREAKDOWN_NEEDS_PARTS_CHANCE = 0.60

# Scheduled work.
DAYS_BETWEEN_INSPECTIONS = 60
INSPECTION_HOURS = (10, 60)           # shortest, longest
MINOR_SCHEDULED_JOBS_PER_YEAR = 3     # these do not ground the aircraft

# Flying: how many flights an available aircraft makes per day, and how likely.
FLIGHTS_PER_DAY_WEIGHTS = {0: 30, 1: 50, 2: 20}
FLIGHT_MINUTES = (45, 270)

# MESS: how many rows get each kind of damage, per table.
MESS_COUNTS = {
    "flight": {"missing_required_value": 12, "end_before_start": 8, "unknown_aircraft": 6,
               "ambiguous_date": 5, "unreadable_time": 4, "time_after_as_of": 4,
               "exact_duplicate_row": 25, "conflicting_rows_same_id": 3,
               "same_flight_new_id": 5, "flight_outside_fleet_time": 4,
               "flight_during_grounding": 10, "flights_overlap": 5,
               "wrong_but_valid_tail": 6,
               "text_case_or_spacing": 60, "time_other_format": 80, "time_without_zone": 40},
    "maintenance_event": {"missing_required_value": 3, "end_before_start": 2,
                          "unknown_aircraft": 2, "ambiguous_date": 1, "unreadable_time": 1,
                          "time_after_as_of": 1, "value_not_in_list": 1,
                          "inspection_not_scheduled": 1, "exact_duplicate_row": 4,
                          "same_event_new_id": 4, "closed_event_lost_end_time": 1,
                          "text_case_or_spacing": 30, "time_other_format": 15,
                          "time_without_zone": 8, "flag_spelling": 20},
    "part_request": {"missing_required_value": 2, "end_before_start": 2, "unknown_part": 2,
                     "unknown_event": 3, "invalid_quantity": 2, "arrived_and_cancelled": 1,
                     "exact_duplicate_row": 3,
                     "text_case_or_spacing": 12, "time_other_format": 10,
                     "time_without_zone": 5},
    "aircraft": {"exact_duplicate_row": 1, "text_case_or_spacing": 2, "time_other_format": 1},
    "part": {"exact_duplicate_row": 1, "text_case_or_spacing": 3},
}
# ==============================================================================

# What each kind means and what a careful cleaner should do with the row.
MESS_KINDS = {
    "text_case_or_spacing": ("repair", "Extra spaces or wrong upper/lower case."),
    "time_other_format": ("repair", "Unambiguous time in another format."),
    "time_without_zone": ("repair", "Time with no zone; the project says all times are UTC."),
    "flag_spelling": ("repair", "is_grounding written as yes/no/true/false."),
    "points_to_duplicate_event": ("repair", "Part request linked to a duplicate event's ID."),
    "exact_duplicate_row": ("reject", "Same ID and same facts sent again (label is on the later copy)."),
    "conflicting_rows_same_id": ("reject", "One ID, different facts. All copies are labelled."),
    "same_flight_new_id": ("reject", "Same flight sent again under a new ID."),
    "same_event_new_id": ("reject", "Same event sent again under a new ID."),
    "same_request_new_id": ("reject", "Same part request sent again under a new ID."),
    "missing_required_value": ("reject", "A required cell is blank."),
    "ambiguous_date": ("reject", "Like 03/04/2025: could be March or April."),
    "unreadable_time": ("reject", "Impossible date or time."),
    "end_before_start": ("reject", "The finish is earlier than the start."),
    "time_after_as_of": ("reject", "A time later than the as-of time."),
    "value_not_in_list": ("reject", "Reason is not one of the allowed reasons."),
    "inspection_not_scheduled": ("reject", "Planned inspection marked unscheduled."),
    "invalid_quantity": ("reject", "Quantity is zero or negative."),
    "arrived_and_cancelled": ("reject", "Request has both an arrival and a cancellation."),
    "unknown_aircraft": ("reject", "Tail number that is not in the aircraft file."),
    "unknown_part": ("reject", "Part number that is not in the part file."),
    "unknown_event": ("reject", "Event ID that is not in the event file."),
    "aircraft_rejected": ("reject", "Child of an aircraft row that must be rejected."),
    "part_rejected": ("reject", "Child of a part row that must be rejected."),
    "event_rejected": ("reject", "Child of an event row that must be rejected."),
    "flight_outside_fleet_time": ("reject", "Flight before joining or after leaving the fleet."),
    "flight_during_grounding": ("reject", "Flight while the aircraft was grounded."),
    "flights_overlap": ("reject", "Two flights by one aircraft at once. Both are labelled."),
    "wrong_but_valid_tail": ("not certain to be caught", "Flight filed under another real fleet member."),
    "closed_event_lost_end_time": ("cannot be caught", "End time lost, so the event looks open."),
}
CANONICAL_TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:00Z")


def minutes(n):
    return timedelta(minutes=round(n))


def hours(n):
    return minutes(n * 60)


def shift(text, delta):
    """Move a time written as text."""
    return to_text(to_time(text) + delta)


# ---------------------------- Step 1: correct data ----------------------------

def new_event(tail, kind, reason, grounding, start, end, requests=(), special=""):
    """One event as a dict. '_special' marks hand-written cases that mess must not break."""
    return {"tail_number": tail, "maintenance_type": kind, "reason": reason,
            "is_grounding": "1" if grounding else "0", "started_at": start,
            "ended_at": end, "_requests": list(requests), "_special": special}


def new_request(part, quantity, requested, arrived="", cancelled=""):
    return {"part_number": part, "quantity": str(quantity), "requested_at": requested,
            "arrived_at": arrived, "cancelled_at": cancelled}


def special_events():
    """Hand-written valid cases that queries and cleaning must handle."""
    return [
        new_event("FAKE-003", "unscheduled", "engine", True, "2024-12-28T09:00:00Z",
                  "2025-01-04T15:00:00Z",
                  [new_request("FAKE-P002", 1, "2024-12-28T12:00:00Z", "2025-01-03T20:00:00Z")],
                  "began before 2025"),
        new_event("FAKE-012", "scheduled", "planned inspection", True, "2025-06-27T08:00:00Z",
                  "2025-07-03T16:00:00Z", special="began before the aircraft joined"),
        new_event("FAKE-005", "unscheduled", "hydraulics", True, "2025-05-06T07:00:00Z",
                  "2025-05-09T07:00:00Z", special="overlaps the next event"),
        new_event("FAKE-005", "unscheduled", "hydraulics", True, "2025-05-06T07:00:00Z",
                  "2025-05-10T19:00:00Z", special="same start and reason, but a genuine second job"),
        new_event("FAKE-009", "unscheduled", "hydraulics", True, "2025-12-22T10:00:00Z", "",
                  [new_request("FAKE-P003", 1, "2025-12-22T13:00:00Z")],
                  "open at year end, part not arrived"),
        new_event("FAKE-006", "unscheduled", "avionics", False, "2025-12-29T11:00:00Z", "",
                  special="open but not grounding"),
        new_event("FAKE-002", "unscheduled", "landing gear", True, "2025-08-12T06:00:00Z",
                  "2025-08-14T18:00:00Z",
                  [new_request("FAKE-P008", 1, "2025-08-12T08:00:00Z", "2025-08-20T09:00:00Z")],
                  "part arrived after the event ended"),
        new_event("FAKE-008", "scheduled", "structure", True, "2025-09-16T06:00:00Z",
                  "2025-09-18T12:00:00Z",
                  [new_request("FAKE-P012", 2, "2025-09-10T09:00:00Z", "2025-09-16T20:00:00Z")],
                  "part requested before the event started"),
        new_event("FAKE-010", "unscheduled", "electrical", True, "2025-10-07T14:00:00Z",
                  "2025-10-09T10:00:00Z",
                  [new_request("FAKE-P005", 1, "2025-10-07T17:00:00Z")],
                  "part never arrived, event closed anyway"),
    ]


def simulate_requests(rng, reason, start):
    """Requests for one breakdown. Returns them and the time the last part is in hand."""
    choices = [p for p in PARTS if p[2] == reason]
    how_many = rng.choices([1, 2], weights=[75, 25])[0]
    requests, ready = [], start
    for part, _, _, median_wait in rng.sample(choices, min(how_many, len(choices))):
        asked = start + hours(rng.uniform(0.5, 4))
        if rng.random() < PART_CANCELLED_AND_REORDERED_CHANCE:
            cancelled = asked + hours(rng.uniform(6, 48))
            requests.append(new_request(part, 1, to_text(asked), "", to_text(cancelled)))
            asked = cancelled + minutes(30)
        if rng.random() < PART_ALREADY_ON_SHELF_CHANCE:
            arrived = asked
        else:  # lognormal: most waits near the median, a few much longer
            arrived = asked + hours(median_wait * rng.lognormvariate(0, 0.5))
        requests.append(new_request(part, rng.choice([1, 1, 1, 2]), to_text(asked), to_text(arrived)))
        ready = max(ready, arrived)
    return requests, ready


def simulate_breakdown(rng, tail, start):
    reasons = list(BREAKDOWN_REASON_WEIGHTS)
    reason = rng.choices(reasons, weights=BREAKDOWN_REASON_WEIGHTS.values())[0]
    requests, ready = [], start
    if rng.random() < BREAKDOWN_NEEDS_PARTS_CHANCE:
        requests, ready = simulate_requests(rng, reason, start)
    repair = max(1, TYPICAL_REPAIR_HOURS[reason] * rng.lognormvariate(0, 0.5))
    grounding = rng.random() < BREAKDOWN_GROUNDS_AIRCRAFT_CHANCE
    return new_event(tail, "unscheduled", reason, grounding, to_text(start),
                     to_text(ready + hours(repair)), requests)


def random_moment(rng, first, last):
    return first + minutes(rng.uniform(0, (last - first).total_seconds() / 60))


def simulate_aircraft_events(rng, tail, first, last):
    """All ordinary events for one aircraft between two datetimes."""
    events = []
    share_of_year = (last - first) / timedelta(days=365)
    rate = LESS_RELIABLE_AIRCRAFT.get(tail, NORMAL_BREAKDOWNS_PER_YEAR)
    for _ in range(round(rate * share_of_year * rng.uniform(0.85, 1.15))):
        events.append(simulate_breakdown(rng, tail, random_moment(rng, first, last)))
    due = first + timedelta(days=rng.uniform(5, DAYS_BETWEEN_INSPECTIONS))
    while due < last:
        start = due.replace(hour=6, minute=0, second=0, microsecond=0)
        end = start + hours(rng.uniform(*INSPECTION_HOURS))
        if start >= first:
            events.append(new_event(tail, "scheduled", "planned inspection", True,
                                    to_text(start), to_text(end)))
        due += timedelta(days=DAYS_BETWEEN_INSPECTIONS + rng.uniform(-6, 6))
    for _ in range(round(MINOR_SCHEDULED_JOBS_PER_YEAR * share_of_year)):
        start = random_moment(rng, first, last)
        events.append(new_event(tail, "scheduled", rng.choice(list(TYPICAL_REPAIR_HOURS)), False,
                                to_text(start), to_text(start + hours(rng.uniform(1, 8)))))
    return events


def hide_the_future(event):
    """At the as-of time nobody knows what happens later, so blank out later times."""
    event["_requests"] = [r for r in event["_requests"] if r["requested_at"] <= AS_OF]
    for row in [event, *event["_requests"]]:
        for column in ("ended_at", "arrived_at", "cancelled_at"):
            if row.get(column, "") > AS_OF:
                row[column] = ""


def simulate_events(rng):
    """Events and part requests, numbered in time order."""
    events = special_events()
    for tail, _, joined, left in AIRCRAFT:
        first, last = max(joined, YEAR_START), left or AS_OF
        for event in simulate_aircraft_events(rng, tail, to_time(first), to_time(last)):
            if left and event["ended_at"] > left:
                continue  # keep it simple: work is finished before an aircraft leaves
            hide_the_future(event)
            events.append(event)
    events.sort(key=lambda e: (e["started_at"], e["tail_number"], e["ended_at"]))
    requests = []
    for number, event in enumerate(events, start=1):
        event["event_id"] = str(number)
        requests += [{"event_id": str(number), "_special": event["_special"], **r}
                     for r in event.pop("_requests")]  # requests of special cases are protected too
    for number, request in enumerate(requests, start=1):
        request["request_id"] = str(number)
    return events, requests


def overlaps(start, end, other_start, other_end):
    """True if two spans share time. A blank end means 'still going'. Touching is fine."""
    return start < (other_end or "9") and other_start < (end or "9")


def grounded(events, tail, start, end):
    return any(e["tail_number"] == tail and e["is_grounding"] == "1"
               and overlaps(start, end, e["started_at"], e["ended_at"]) for e in events)


def simulate_flights(rng, events):
    """Up to two flights a day per aircraft, never while it is grounded."""
    flights = []
    for tail, _, joined, left in AIRCRAFT:
        own_events = [e for e in events if e["tail_number"] == tail]
        day, last = to_time(max(joined, YEAR_START)), to_time(left or AS_OF)
        while day < last:
            count = rng.choices(list(FLIGHTS_PER_DAY_WEIGHTS),
                                weights=FLIGHTS_PER_DAY_WEIGHTS.values())[0]
            # Slot starts are 8 hours apart and flights are shorter, so they never overlap.
            for slot_hour in (6, 14)[:count]:
                start = day + hours(slot_hour) + minutes(rng.uniform(0, 180))
                end = start + minutes(rng.uniform(*FLIGHT_MINUTES))
                flight = {"tail_number": tail, "took_off_at": to_text(start), "landed_at": to_text(end)}
                if not grounded(own_events, tail, flight["took_off_at"], flight["landed_at"]):
                    flights.append(flight)
            day += timedelta(days=1)
    flights.sort(key=lambda f: (f["took_off_at"], f["tail_number"]))
    for number, flight in enumerate(flights, start=1):
        flight["flight_id"] = str(number)
    return flights


def simulate():
    rng = random.Random(SEED)
    events, requests = simulate_events(rng)
    return {
        "aircraft": [dict(zip(COLUMNS["aircraft"], a)) for a in AIRCRAFT],
        "part": [dict(zip(COLUMNS["part"], p[:3])) for p in PARTS],
        "flight": simulate_flights(rng, events),
        "maintenance_event": events,
        "part_request": requests,
    }


# ---------------------------- Step 2: known damage ----------------------------
# Each damaged row is labelled in row["_mess"]. A row gets at most one 'reject'
# label, so the answer key is clear about why it should be rejected.

def pick(rng, rows, count, condition=lambda row: True):
    """Choose undamaged rows that are not hand-written special cases."""
    free = [r for r in rows if not r["_mess"] and not r.get("_special")
            and not r.get("_keep") and condition(r)]
    if len(free) < count:
        raise ValueError(f"Need {count} rows to damage, only {len(free)} available")
    return rng.sample(free, count)


def add_row(rows, row, label, id_column=None):
    """Append a copy of a row; give it the next ID if id_column is named."""
    row = {**row, "_mess": [label], "_special": ""}
    if id_column:
        row[id_column] = str(max(int(r[id_column]) for r in rows) + 1)
    rows.append(row)
    return row


def ambiguous(text):
    return to_time(text).strftime("%d/%m/%Y %H:%M")


def can_be_ambiguous(text):
    moment = to_time(text)
    return moment.day <= 12 and moment.day != moment.month


def damage_cells(rng, table, rows, counts, start, end):
    """Kinds that spoil one cell of an existing row; shared by flights and events."""
    required = {"flight": ["tail_number", "took_off_at", "landed_at"],
                "maintenance_event": ["reason", "started_at", "is_grounding"],
                "part_request": ["quantity", "part_number"]}[table]
    for i, row in enumerate(pick(rng, rows, counts.get("missing_required_value", 0))):
        row[required[i % len(required)]] = ""
        row["_mess"].append("missing_required_value")
    for row in pick(rng, rows, counts.get("end_before_start", 0), lambda r: r[end] > r[start]):
        row[start], row[end] = row[end], row[start]
        row["_mess"].append("end_before_start")
    for row in pick(rng, rows, counts.get("unknown_aircraft", 0)):
        row["tail_number"] = "FAKE-099"
        row["_mess"].append("unknown_aircraft")
    for row in pick(rng, rows, counts.get("ambiguous_date", 0), lambda r: can_be_ambiguous(r[start])):
        row[start] = ambiguous(row[start])
        row["_mess"].append("ambiguous_date")
    for i, row in enumerate(pick(rng, rows, counts.get("unreadable_time", 0))):
        row[start] = ["2025-02-30T08:00:00Z", "2025-06-11T27:15:00Z"][i % 2]
        row["_mess"].append("unreadable_time")
    for row in pick(rng, rows, counts.get("time_after_as_of", 0), lambda r: r[end]):
        row[end] = shift(AS_OF, timedelta(days=rng.randint(5, 60), hours=9))
        row["_mess"].append("time_after_as_of")


def damage_events(rng, events, requests, counts):
    damage_cells(rng, "maintenance_event", events, counts, "started_at", "ended_at")
    for row in pick(rng, events, counts["value_not_in_list"]):
        row["reason"] = "gremlins"
        row["_mess"].append("value_not_in_list")
    for row in pick(rng, events, counts["inspection_not_scheduled"],
                    lambda r: r["reason"] == "planned inspection"):
        row["maintenance_type"] = "unscheduled"
        row["_mess"].append("inspection_not_scheduled")
    # Non-grounding on purpose, so this uncatchable mess does not distort readiness.
    for row in pick(rng, events, counts["closed_event_lost_end_time"],
                    lambda r: r["is_grounding"] == "0" and r["ended_at"]):
        row["ended_at"] = ""
        row["_mess"].append("closed_event_lost_end_time")
    for row in pick(rng, events, counts["exact_duplicate_row"]):
        row["_keep"] = True
        add_row(events, row, "exact_duplicate_row")
    duplicate_events(rng, events, requests, counts["same_event_new_id"])


def duplicate_events(rng, events, requests, count):
    """Send some events again under a new ID, together with their part requests."""
    has_parts = {r["event_id"] for r in requests}
    originals = pick(rng, events, count, lambda e: e["event_id"] in has_parts)
    for i, original in enumerate(originals):
        original["_keep"] = True
        copy = add_row(events, original, "same_event_new_id", "event_id")
        for request in [r for r in requests if r["event_id"] == original["event_id"]]:
            if i % 2:  # the request is linked only to the copy
                request["event_id"] = copy["event_id"]
                request["_mess"].append("points_to_duplicate_event")
            else:      # the request was sent twice as well
                request["_keep"] = True
                again = add_row(requests, request, "same_request_new_id", "request_id")
                again["event_id"] = copy["event_id"]
                again["_mess"].append("points_to_duplicate_event")


def is_reject(row):
    return any(MESS_KINDS[k][0] == "reject" for k in row["_mess"])


def damage_requests(rng, events, requests, counts):
    # First label requests whose event will be rejected (its duplicates do not count).
    surviving = {e["event_id"] for e in events if not is_reject(e)}
    duplicates = {e["event_id"] for e in events if "same_event_new_id" in e["_mess"]}
    for row in requests:
        if row["event_id"] not in surviving | duplicates:
            row["_mess"].append("event_rejected")
    damage_cells(rng, "part_request", requests, counts, "requested_at", "arrived_at")
    for row in pick(rng, requests, counts["unknown_part"]):
        row["part_number"] = "FAKE-P999"
        row["_mess"].append("unknown_part")
    for i, row in enumerate(pick(rng, requests, counts["invalid_quantity"])):
        row["quantity"] = ["0", "-1"][i % 2]
        row["_mess"].append("invalid_quantity")
    for row in pick(rng, requests, counts["arrived_and_cancelled"], lambda r: r["arrived_at"]):
        row["cancelled_at"] = row["arrived_at"]
        row["_mess"].append("arrived_and_cancelled")
    for row in pick(rng, requests, counts["exact_duplicate_row"]):
        row["_keep"] = True
        add_row(requests, row, "exact_duplicate_row")
    for row in pick(rng, requests, counts["unknown_event"]):
        add_row(requests, row, "unknown_event", "request_id")["event_id"] = "99999"


def fits(flights, events, tail, start, end):
    """True if an invented flight would touch no other flight and no grounding."""
    busy = any(f["tail_number"] == tail and overlaps(start, end, f["took_off_at"], f["landed_at"])
               for f in flights)
    return not busy and not grounded(events, tail, start, end)


def add_flights_during_groundings(rng, flights, events, count):
    """Half fully inside the grounding, half taking off just before it starts."""
    candidates = pick(rng, events, 60, lambda e: e["is_grounding"] == "1" and e["ended_at"]
                      and to_time(e["ended_at"]) - to_time(e["started_at"]) > hours(6))
    added = 0
    for event in candidates:
        if added == count:
            return
        offset = 90 if added % 2 else -40
        start = shift(event["started_at"], minutes(offset))
        end = shift(start, minutes(100))
        in_the_way = any(f["tail_number"] == event["tail_number"]
                         and overlaps(start, end, f["took_off_at"], f["landed_at"]) for f in flights)
        if not in_the_way and start > YEAR_START:
            add_row(flights, {"tail_number": event["tail_number"], "took_off_at": start,
                              "landed_at": end}, "flight_during_grounding", "flight_id")
            added += 1
    raise ValueError("Not enough groundings to place conflicting flights in")


def damage_flights(rng, flights, events, counts):
    damage_cells(rng, "flight", flights, counts, "took_off_at", "landed_at")
    for row in pick(rng, flights, counts["exact_duplicate_row"]):
        row["_keep"] = True
        add_row(flights, row, "exact_duplicate_row")
    for row in pick(rng, flights, counts["same_flight_new_id"]):
        row["_keep"] = True
        add_row(flights, row, "same_flight_new_id", "flight_id")
    for row in pick(rng, flights, counts["conflicting_rows_same_id"]):
        add_row(flights, {**row, "landed_at": shift(row["landed_at"], minutes(45))},
                "conflicting_rows_same_id")
        row["_mess"].append("conflicting_rows_same_id")
    for i in range(counts["flight_outside_fleet_time"]):
        # FAKE-012 had not joined yet; FAKE-011 had already left.
        tail, day = ("FAKE-011", "2025-11-1") if i % 4 == 3 else ("FAKE-012", "2025-06-1")
        add_row(flights, {"tail_number": tail, "took_off_at": f"{day}{i}T10:00:00Z",
                          "landed_at": f"{day}{i}T12:10:00Z"}, "flight_outside_fleet_time", "flight_id")
    add_flights_during_groundings(rng, flights, events, counts["flight_during_grounding"])
    for row in pick(rng, flights, counts["flights_overlap"],
                    lambda r: fits([f for f in flights if f is not r], events, r["tail_number"],
                                   r["took_off_at"], shift(r["landed_at"], minutes(20)))):
        add_row(flights, {**row, "took_off_at": shift(row["took_off_at"], minutes(20)),
                          "landed_at": shift(row["landed_at"], minutes(20))},
                "flights_overlap", "flight_id")
        row["_mess"].append("flights_overlap")
    # Last, and deliberately without checking what it bumps into: a real typo would not check.
    for row in pick(rng, flights, counts["wrong_but_valid_tail"]):
        row["tail_number"] = rng.choice([a[0] for a in AIRCRAFT[:10] if a[0] != row["tail_number"]])
        row["_mess"].append("wrong_but_valid_tail")


def add_bad_parents(data):
    """One aircraft and one part that must be rejected, with children, to test cascades."""
    data["aircraft"].append({"tail_number": "FAKE-013", "model": "Pretend Pickle 20",
                             "joined_fleet_at": "", "left_fleet_at": "",
                             "_mess": ["missing_required_value"]})
    for day in (3, 4, 5):
        add_row(data["flight"], {"tail_number": "FAKE-013", "took_off_at": f"2025-03-0{day}T09:00:00Z",
                                 "landed_at": f"2025-03-0{day}T11:00:00Z"}, "aircraft_rejected", "flight_id")
    event = add_row(data["maintenance_event"],
                    new_event("FAKE-013", "unscheduled", "engine", True, "2025-03-06T08:00:00Z",
                              "2025-03-08T08:00:00Z"), "aircraft_rejected", "event_id")
    request = new_request("FAKE-P001", 1, "2025-03-06T10:00:00Z", "2025-03-07T10:00:00Z")
    add_row(data["part_request"], {**request, "event_id": event["event_id"]}, "event_rejected", "request_id")
    data["part"].append({"part_number": "FAKE-P013", "part_name": "Pretend mystery knob",
                         "category": "", "_mess": ["missing_required_value"]})
    special = next(e for e in data["maintenance_event"] if e.get("_special") == "began before 2025")
    request = new_request("FAKE-P013", 1, "2025-01-02T10:00:00Z", "2025-01-03T10:00:00Z")
    add_row(data["part_request"], {**request, "event_id": special["event_id"]}, "part_rejected", "request_id")


# Formatting mess. It changes how a value is written, not what it means, so it can
# land on any row, including one that will be rejected for another reason.

def messy_text(rng, text, keep_case):
    versions = [f" {text}", f"{text}  ", text.replace(" ", "  ")]
    if not keep_case:
        versions += [text.lower(), text.upper(), text.title()]
    return rng.choice([v for v in versions if v != text])


def other_time_format(rng, text):
    moment = to_time(text)
    ahead = (moment + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%S+02:00")
    return rng.choice([moment.strftime("%Y-%m-%dT%H:%MZ"), ahead, moment.strftime("%d %b %Y %H:%M UTC")])


def is_good_time(text):
    try:
        return bool(CANONICAL_TIME.fullmatch(text) and to_time(text))
    except ValueError:
        return False


def damage_formatting(rng, table, rows, counts):
    columns = COLUMNS[table]
    texts = [c for c in columns if c in ("tail_number", "model", "part_number", "part_name",
                                         "category", "maintenance_type", "reason")]
    times = [c for c in columns if c.endswith("_at")]
    has_text = [r for r in rows if any(r[c] for c in texts)]
    for row in rng.sample(has_text, counts.get("text_case_or_spacing", 0)):
        column = rng.choice([c for c in texts if row[c]])
        row[column] = messy_text(rng, row[column], keep_case=column in ("model", "part_name"))
        row["_mess"].append("text_case_or_spacing")
    for kind in ("time_other_format", "time_without_zone"):
        free = [r for r in rows if any(is_good_time(r[c]) for c in times)]
        for row in rng.sample(free, counts.get(kind, 0)):
            column = rng.choice([c for c in times if is_good_time(row[c])])
            row[column] = (other_time_format(rng, row[column]) if kind == "time_other_format"
                           else row[column].replace("T", " ").replace("Z", ""))
            row["_mess"].append(kind)
    flagged = [r for r in rows if r.get("is_grounding")]
    for row in rng.sample(flagged, counts.get("flag_spelling", 0)):
        words = {"1": ["yes", "Y", "TRUE"], "0": ["no", "N", "False"]}
        row["is_grounding"] = rng.choice(words[row["is_grounding"]])
        row["_mess"].append("flag_spelling")


def damage(data):
    rng = random.Random(SEED + 1)  # separate, so changing the mess never changes the fleet's story
    for rows in data.values():
        for row in rows:
            row["_mess"] = []
    damage_events(rng, data["maintenance_event"], data["part_request"], MESS_COUNTS["maintenance_event"])
    damage_requests(rng, data["maintenance_event"], data["part_request"], MESS_COUNTS["part_request"])
    damage_flights(rng, data["flight"], data["maintenance_event"], MESS_COUNTS["flight"])
    for table in ("aircraft", "part"):
        for row in pick(rng, data[table], MESS_COUNTS[table]["exact_duplicate_row"]):
            add_row(data[table], row, "exact_duplicate_row")
    add_bad_parents(data)
    for table, rows in data.items():
        damage_formatting(rng, table, rows, MESS_COUNTS[table])


# ----------------------------------- Output -----------------------------------

def answer_key(data):
    """For each kind and table: how many rows, and their line numbers in the raw CSV."""
    kinds = {}
    for kind, (action, meaning) in MESS_KINDS.items():
        tables = {}
        for table, rows in data.items():
            # Line 1 of a CSV is the header, so the first row is on line 2.
            lines = [i for i, row in enumerate(rows, start=2) if kind in row["_mess"]]
            if lines:
                tables[table] = {"rows": len(lines), "raw_lines": lines}
        kinds[kind] = {"expected": action, "meaning": meaning, "tables": tables}
    return {"warning": "Answer key for checking only. clean.py must never read this file.",
            "seed": SEED, "kinds": kinds}


def main():
    data = simulate()
    print("generate: correct rows  ", {t: len(r) for t, r in data.items()})
    damage(data)
    for table, rows in data.items():
        write_csv(rows, COLUMNS[table], RAW_DIR / f"{table}.csv")
    key = json.dumps(answer_key(data), indent=1)
    (RAW_DIR / "injected_mess.json").write_text(key + "\n", encoding="utf-8")
    print("generate: raw rows      ", {t: len(r) for t, r in data.items()})


if __name__ == "__main__":
    main()
