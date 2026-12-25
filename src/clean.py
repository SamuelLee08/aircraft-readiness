"""Stage 2: turn data/raw/*.csv into rows the database will accept.

Rule: repair a value only when the right answer is certain. Otherwise reject the
whole row and say why. Nothing disappears silently: raw rows = clean + rejected.

Policies worth knowing
- Times with no zone are read as UTC, because docs/domain-notes.md says all times are UTC.
- Dates like 03/04/2025 are rejected: we cannot know which number is the month.
- A time before EARLIEST_YEAR is a typing mistake, so it counts as unreadable.
- An unreadable optional time rejects the row. Blanking it would wrongly say "still open".
- Same ID, same facts: keep the first copy. Same ID, different facts: reject all copies.
  Facts are compared after tidying, so formatting alone never makes a conflict. They are
  compared before bad rows go, so a copy that is broken still counts against the others.
- Same flight or event under a new ID, identical in every other column: keep the first.
  Part requests linked to a dropped event copy are re-linked to the copy we kept.
- Flight during a grounding: reject the flight, keep the event. We cannot prove which is
  wrong, but losing one flight costs a few flight hours, while losing the event would
  erase its downtime and part requests. If one event rejects many flights, warn: it has
  probably lost its end time. The warning changes no rows; a person must look.
- Two flights by one aircraft at the same time: reject both; nothing says which is right.
  If one flight overlaps many others, warn: its landing date is probably wrong.
- A blank line is a row with every value missing, so it is rejected and logged like one.
- Children of a rejected parent are rejected too, with their own reason.

Valid, so left alone: overlapping events, parts requested before or arriving after their
event, and events that began before the aircraft joined the fleet.
"""
import json
import re
from collections import Counter
from datetime import datetime, timezone

import pandas as pd

from common import AS_OF, CLEAN_DIR, COLUMNS, RAW_DIR, read_csv, to_text, write_csv

REASONS = ["planned inspection", "engine", "hydraulics", "electrical",
           "landing gear", "avionics", "structure"]
ALLOWED_VALUES = {
    "maintenance_type": ["scheduled", "unscheduled"],
    "reason": REASONS,
    "category": REASONS[1:],  # every reason except planned inspection
    "is_grounding": ["0", "1"],
}
OPTIONAL = ["left_fleet_at", "ended_at", "arrived_at", "cancelled_at"]
FLAG_WORDS = {"yes": "1", "y": "1", "true": "1", "no": "0", "n": "0", "false": "0"}
# [0-9] rather than \d, because \d also matches digits from other alphabets.
ID_PATTERNS = {"tail_number": r"FAKE-[0-9]{3}", "part_number": r"FAKE-P[0-9]{3}"}
WHOLE_NUMBER = r"[1-9][0-9]{0,17}"  # up to 18 digits: SQLite cannot store every 19-digit number
EARLIEST_YEAR = 1950  # far older than any aircraft here, so an earlier year is a mistake

# Warn when one event, or one flight, rejects at least this many other flights.
# Events: in our data a genuine one never rejects more than 1, while blanking an end time
# rejects 5 or more for 148 of 149. (The other is so near the as-of time that only 1 flight
# follows it.) Flights: in our data an overlapping one never clashes with more than 1 other.
# In a trial, landing 7 days late rejected 5 or more for 2,052 of 2,500 flights, but landing
# 1 or 2 days late never did, so short mistakes give no warning.
MANY_FLIGHTS_REJECTED = 5

# Each accepted time format: exact shape, how to read it, and the repair name.
# Matched with re.ASCII, so that \d means 0-9 only.
TIME_SHAPES = [
    (r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", "%Y-%m-%dT%H:%M:%SZ", None),  # already right
    (r"\d{4}-\d\d-\d\dT\d\d:\d\dZ", "%Y-%m-%dT%H:%MZ", "time_other_format"),
    (r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d", "%Y-%m-%dT%H:%M:%S%z", "time_other_format"),
    (r"\d\d [A-Z][a-z]{2} \d{4} \d\d:\d\d UTC", "%d %b %Y %H:%M UTC", "time_other_format"),
    (r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", "%Y-%m-%d %H:%M:%S", "time_without_zone"),
]
AMBIGUOUS_DATE = r"\d\d/\d\d/\d{4}.*"

REJECTED_COLUMNS = ["source_table", "raw_line", "row_id", "reason", "detail", "raw_row"]
REPAIR_COLUMNS = ["source_table", "raw_line", "column", "raw_value", "clean_value", "reason"]
WARNING_COLUMNS = ["event_id", "tail_number", "started_at", "is_open", "flights_rejected", "flight_id"]


class Log:
    """Remembers every repair and every rejected row."""

    def __init__(self):
        self.raw = {}       # table -> the untouched raw rows, by line number
        self.repairs = []   # one entry per repaired cell
        self.rejected = []  # one entry per rejected row
        self.warnings = []  # one entry per event or flight that rejected suspiciously many flights

    def repair(self, table, line, column, before, after, reason):
        self.repairs.append({"source_table": table, "raw_line": line, "column": column,
                             "raw_value": before, "clean_value": after, "reason": reason})

    def warn_event(self, event, flights_rejected):
        self.warnings.append({"event_id": event.event_id, "tail_number": event.tail_number,
                              "started_at": event.started_at,
                              "is_open": "0" if event.ended_at else "1",
                              "flights_rejected": flights_rejected, "flight_id": ""})

    def warn_flight(self, flight, flights_rejected):
        """Same columns; event_id and is_open are blank because they do not apply to a flight."""
        self.warnings.append({"event_id": "", "tail_number": flight.tail_number,
                              "started_at": flight.took_off_at, "is_open": "",
                              "flights_rejected": flights_rejected, "flight_id": flight.flight_id})

    def reject(self, table, df, mask, reason, detail=""):
        """Record the rows where mask is True and return the others."""
        for line in df.index[mask]:
            original = self.raw[table].loc[line]
            self.rejected.append({
                "source_table": table, "raw_line": line, "row_id": original.iloc[0].strip(),
                "reason": reason, "detail": detail[line] if isinstance(detail, dict) else detail,
                "raw_row": json.dumps(original.to_dict())})
        return df[~mask]


# ------------------------------ One cell at a time ------------------------------

def fix_text(column, text):
    """Trim, squeeze repeated spaces, and fix case where only one case is allowed."""
    text = " ".join(text.split())
    if column in ID_PATTERNS:
        return text.upper()
    if column in ALLOWED_VALUES and column != "is_grounding":  # flag words are fixed separately
        return text.lower()
    return text  # names keep their case: we cannot know which case was meant


def fix_time(text):
    """Return (clean time, repair name, problem). Exactly one of time/problem is set."""
    for shape, layout, repair in TIME_SHAPES:
        if re.fullmatch(shape, text, re.ASCII):
            try:
                moment = datetime.strptime(text, layout)
                if moment.tzinfo is None:
                    moment = moment.replace(tzinfo=timezone.utc)
                if moment.year < EARLIEST_YEAR:
                    return None, None, "unreadable_time"
                return to_text(moment), repair, None
            # Right shape, but for example 30 February, or past year 9999 once in UTC.
            except (ValueError, OverflowError):
                return None, None, "unreadable_time"
    if re.fullmatch(AMBIGUOUS_DATE, text, re.ASCII):
        return None, None, "ambiguous_date"
    return None, None, "unreadable_time"


def tidy_cells(table, df, log):
    """Repair formatting in every cell. Returns the data and {line: time problem}."""
    df, problems = df.copy(), {}
    for column in COLUMNS[table]:
        fixed = []
        for line, before in df[column].items():
            after = fix_text(column, before)
            if after != before:
                log.repair(table, line, column, before, after, "text_case_or_spacing")
            if column == "is_grounding" and after.lower() in FLAG_WORDS:
                flag = FLAG_WORDS[after.lower()]
                log.repair(table, line, column, before, flag, "flag_spelling")
                after = flag
            if column.endswith("_at") and after:
                time, repair, problem = fix_time(after)
                if problem:
                    problems.setdefault(line, (problem, column))
                elif repair:
                    log.repair(table, line, column, before, time, repair)
                after = time or after
            fixed.append(after)
        df[column] = pd.Series(fixed, index=df.index, dtype=str)  # stays text even with no rows
    return df, problems


# ------------------------------ One row at a time -------------------------------

def reject_bad_cells(table, df, problems, log):
    """Missing values, unreadable times, bad IDs, values not in the fixed lists."""
    required = [c for c in COLUMNS[table] if c not in OPTIONAL]
    df = log.reject(table, df, (df[required] == "").any(axis=1), "missing_required_value")
    for problem in ("ambiguous_date", "unreadable_time"):
        bad = {line: column for line, (name, column) in problems.items() if name == problem}
        df = log.reject(table, df, df.index.isin(list(bad)), problem, bad)
    id_column = COLUMNS[table][0]
    pattern = ID_PATTERNS.get(id_column, WHOLE_NUMBER)
    df = log.reject(table, df, ~df[id_column].str.fullmatch(pattern), "invalid_id")
    for column, allowed in ALLOWED_VALUES.items():
        if column in df:
            df = log.reject(table, df, ~df[column].isin(allowed), "value_not_in_list", column)
    return df


def reject_bad_times(table, df, start, ends, log, same_time_ok=False):
    """The finish must follow the start, and nothing may be later than the as-of time."""
    backwards = pd.Series(False, index=df.index)
    for end in ends:
        wrong = (df[end] < df[start]) if same_time_ok else (df[end] <= df[start])
        backwards |= wrong & (df[end] != "")
    df = log.reject(table, df, backwards, "end_before_start")
    late = (df[[start, *ends]] > AS_OF).any(axis=1)
    return log.reject(table, df, late, "time_after_as_of")


# --------------------------- Comparing rows and tables ---------------------------

def drop_repeats(table, df, key, same_reason, conflict_reason, log, ignore=()):
    """Rows sharing a key: keep the first if the rest agree, otherwise reject them all.

    ignore: columns allowed to differ, such as the row's own ID.
    Returns the data and {dropped line: kept line}.
    """
    compare = [c for c in COLUMNS[table] if c not in ignore]
    agrees = df.duplicated(compare, keep=False)
    keys = pd.Series(list(zip(*(df[c] for c in key))), index=df.index, dtype=object)
    versions = Counter(keys[~df.duplicated(compare)])  # key -> how many different rows share it
    conflict = keys.map(lambda k: versions[k] > 1).astype(bool)
    df = log.reject(table, df, conflict, conflict_reason)
    first_line, kept = {}, {}
    for line, *facts in df.loc[agrees[df.index], compare].itertuples():
        first = first_line.setdefault(tuple(facts), line)
        if first != line:
            kept[line] = first
    detail = {line: f"kept raw line {first}" for line, first in kept.items()}
    return log.reject(table, df, df.index.isin(list(kept)), same_reason, detail), kept


def reject_orphans(table, df, column, parent_name, parents, raw_parent_ids, log):
    """Remove children with no surviving parent. The reason says whether the parent
    never existed (unknown_...) or was itself rejected (..._rejected)."""
    unknown = ~df[column].isin(raw_parent_ids)
    df = log.reject(table, df, unknown, f"unknown_{parent_name}")
    return log.reject(table, df, ~df[column].isin(parents[column]), f"{parent_name}_rejected")


def reject_flights_outside_fleet_time(flights, aircraft, log):
    stay = aircraft.set_index("tail_number")
    joined = flights["tail_number"].map(stay["joined_fleet_at"])
    left = flights["tail_number"].map(stay["left_fleet_at"])
    outside = (flights["took_off_at"] < joined) | ((left != "") & (flights["landed_at"] > left))
    return log.reject("flight", flights, outside, "flight_outside_fleet_time")


def reject_flights_during_groundings(flights, events, log):
    """A flight may touch a grounding (land exactly as it starts) but not share time."""
    grounding = events[events["is_grounding"] == "1"]
    conflicts = {}
    for event in grounding.itertuples():
        clash = (flights["tail_number"] == event.tail_number) & (flights["landed_at"] > event.started_at)
        if event.ended_at:  # an open event has no end, so every later flight clashes
            clash &= flights["took_off_at"] < event.ended_at
        for line in flights.index[clash]:
            conflicts.setdefault(line, f"grounded by event {event.event_id}")
        # Counts every flight this event clashes with, even if rejected_rows.csv, which has
        # room for one event per flight, names another. So no bad event hides behind another.
        if clash.sum() >= MANY_FLIGHTS_REJECTED:
            log.warn_event(event, int(clash.sum()))
    mask = flights.index.isin(list(conflicts))
    return log.reject("flight", flights, mask, "flight_during_grounding", conflicts)


def warn_about_long_flights(suspects, flights, log):
    """Warn about each flight that overlaps many others. Good flights caught inside a long
    one overlap only that one, so the warning names the likely culprit, not its victims."""
    for suspect in suspects.sort_index().itertuples():
        clash = ((flights["tail_number"] == suspect.tail_number)
                 & (flights["took_off_at"] < suspect.landed_at)
                 & (flights["landed_at"] > suspect.took_off_at))
        others = int(clash.sum()) - 1  # a flight always overlaps itself
        if others >= MANY_FLIGHTS_REJECTED:
            log.warn_flight(suspect, others)


def reject_overlapping_flights(flights, log):
    """Walk through each aircraft's flights in order, comparing with the latest landing so far."""
    clashes = {}
    ordered = flights.sort_values(["tail_number", "took_off_at", "flight_id"])
    for _, group in ordered.groupby("tail_number"):
        latest = None
        for flight in group.itertuples():
            if latest is not None and flight.took_off_at < latest.landed_at:
                clashes.setdefault(flight.Index, f"overlaps flight {latest.flight_id}")
                clashes.setdefault(latest.Index, f"overlaps flight {flight.flight_id}")
            if latest is None or flight.landed_at > latest.landed_at:
                latest = flight
    warn_about_long_flights(ordered.loc[list(clashes)], flights, log)
    return log.reject("flight", flights, flights.index.isin(list(clashes)), "flights_overlap", clashes)


# --------------------------------- Each table ---------------------------------

def prepare(table, log):
    """Steps every table needs first: read, tidy, and reject unusable cells."""
    raw = read_csv(RAW_DIR / f"{table}.csv")
    raw.index += 2  # label each row with its line number in the CSV (line 1 is the header)
    log.raw[table] = raw
    df, problems = tidy_cells(table, raw, log)
    return df, reject_bad_cells(table, df, problems, log)


def drop_repeated_ids(table, tidy, df, log):
    """Look for conflicts in tidy, which still has the rows already rejected from df."""
    id_column = COLUMNS[table][0]
    versions = tidy.drop_duplicates(COLUMNS[table])
    conflicting = versions.loc[versions.duplicated(id_column), id_column]
    df = log.reject(table, df, df[id_column].isin(conflicting), "conflicting_rows_same_id")
    return drop_repeats(table, df, [id_column], "exact_duplicate_row", "", log)[0]


def clean_aircraft(log):
    tidy, df = prepare("aircraft", log)
    df = reject_bad_times("aircraft", df, "joined_fleet_at", ["left_fleet_at"], log)
    return drop_repeated_ids("aircraft", tidy, df, log), set(tidy["tail_number"])


def clean_parts(log):
    tidy, df = prepare("part", log)
    df = drop_repeated_ids("part", tidy, df, log)
    # Two part numbers with one name: we cannot tell which number is right.
    df = log.reject("part", df, df.duplicated("part_name", keep=False), "part_name_used_twice")
    return df, set(tidy["part_number"])


def clean_events(aircraft, raw_tails, log):
    """Returns events, every event ID seen, and {duplicate event ID: kept event ID}."""
    table = "maintenance_event"
    tidy, df = prepare(table, log)
    unplanned = (df["reason"] == "planned inspection") & (df["maintenance_type"] != "scheduled")
    df = log.reject(table, df, unplanned, "inspection_not_scheduled")
    df = reject_bad_times(table, df, "started_at", ["ended_at"], log)
    df = drop_repeated_ids(table, tidy, df, log)
    df = reject_orphans(table, df, "tail_number", "aircraft", aircraft, raw_tails, log)
    # Every column except the ID must match, so similar but genuine events survive.
    facts = COLUMNS[table][1:]
    df, kept = drop_repeats(table, df, facts, "same_event_new_id", "", log, ignore=["event_id"])
    new_ids = {tidy.at[dropped, "event_id"]: tidy.at[first, "event_id"] for dropped, first in kept.items()}
    return df, set(tidy["event_id"]), new_ids


def clean_flights(aircraft, raw_tails, events, log):
    table = "flight"
    tidy, df = prepare(table, log)
    df = reject_bad_times(table, df, "took_off_at", ["landed_at"], log)
    df = drop_repeated_ids(table, tidy, df, log)
    df = reject_orphans(table, df, "tail_number", "aircraft", aircraft, raw_tails, log)
    # One aircraft cannot make two flights at once, so an identical flight is a repeat.
    facts = COLUMNS[table][1:]
    df, _ = drop_repeats(table, df, facts, "same_flight_new_id", "", log, ignore=["flight_id"])
    df = reject_flights_outside_fleet_time(df, aircraft, log)
    df = reject_flights_during_groundings(df, events, log)
    return reject_overlapping_flights(df, log)


def clean_requests(parts, raw_parts, events, raw_events, new_event_ids, log):
    table = "part_request"
    tidy, df = prepare(table, log)
    df = log.reject(table, df, ~df["quantity"].str.fullmatch(WHOLE_NUMBER), "invalid_quantity")
    both = (df["arrived_at"] != "") & (df["cancelled_at"] != "")
    df = log.reject(table, df, both, "arrived_and_cancelled")
    df = reject_bad_times(table, df, "requested_at", ["arrived_at", "cancelled_at"], log, same_time_ok=True)
    df = drop_repeated_ids(table, tidy, df, log)
    # Re-link requests whose event was dropped as a duplicate.
    relinked = df["event_id"].map(lambda e: new_event_ids.get(e, e))
    for line in df.index[relinked != df["event_id"]]:
        log.repair(table, line, "event_id", df.at[line, "event_id"], relinked[line],
                   "points_to_duplicate_event")
    df = df.assign(event_id=relinked)
    df = reject_orphans(table, df, "event_id", "event", events, raw_events, log)
    df = reject_orphans(table, df, "part_number", "part", parts, raw_parts, log)
    key = ["event_id", "part_number", "requested_at"]  # must be unique in the schema
    return drop_repeats(table, df, key, "same_request_new_id", "conflicting_requests", log,
                        ignore=["request_id"])[0]


# ----------------------------------- Output -----------------------------------

def summarise(log):
    """One line per table, action and reason, counting rows (not cells)."""
    rejected = pd.DataFrame(log.rejected, columns=REJECTED_COLUMNS)
    repairs = pd.DataFrame(log.repairs, columns=REPAIR_COLUMNS)
    repairs = repairs.drop_duplicates(["source_table", "raw_line", "reason"])
    gone = set(zip(rejected["source_table"], rejected["raw_line"]))
    repairs["later"] = [pair in gone for pair in zip(repairs["source_table"], repairs["raw_line"])]
    lines = []
    for (table, reason), group in repairs.groupby(["source_table", "reason"]):
        lines.append([table, "repaired", reason, len(group), int(group["later"].sum())])
    for (table, reason), group in rejected.groupby(["source_table", "reason"]):
        lines.append([table, "rejected", reason, len(group), ""])
    return lines


def write_warnings(log):
    """Print and save the warnings. The file is written even when empty, to replace an old one."""
    print(f"clean:    warnings {len(log.warnings)}")
    for w in log.warnings:
        if w["flight_id"]:
            print(f"clean:    WARNING flight {w['flight_id']} on {w['tail_number']}, took off "
                  f"{w['started_at']}, overlaps {w['flights_rejected']} other flights, all rejected. Check its landing time.")
            continue
        state = "still open" if w["is_open"] == "1" else "closed"
        print(f"clean:    WARNING event {w['event_id']} on {w['tail_number']}, started {w['started_at']}, "
              f"{state}, rejected {w['flights_rejected']} flights. Check its end time.")
    write_csv(log.warnings, WARNING_COLUMNS, CLEAN_DIR / "warnings.csv")


def write_outputs(tables, log):
    for table, df in tables.items():
        kept = len(df)
        lost = sum(r["source_table"] == table for r in log.rejected)
        if kept + lost != len(log.raw[table]):
            raise RuntimeError(f"{table}: rows went missing without being logged")
        write_csv(df, COLUMNS[table], CLEAN_DIR / f"{table}.csv")
        print(f"clean:    {table:18} raw {len(log.raw[table]):5}  clean {kept:5}  rejected {lost:4}")
    write_csv(log.rejected, REJECTED_COLUMNS, CLEAN_DIR / "rejected_rows.csv")
    write_csv(log.repairs, REPAIR_COLUMNS, CLEAN_DIR / "repaired_cells.csv")
    summary = pd.DataFrame(summarise(log), columns=["source_table", "action", "reason", "rows",
                                                   "of_which_later_rejected"])
    write_csv(summary, list(summary.columns), CLEAN_DIR / "cleaning_log.csv")
    write_warnings(log)


def main():
    log = Log()
    aircraft, raw_tails = clean_aircraft(log)
    parts, raw_parts = clean_parts(log)
    events, raw_events, new_event_ids = clean_events(aircraft, raw_tails, log)
    flights = clean_flights(aircraft, raw_tails, events, log)
    requests = clean_requests(parts, raw_parts, events, raw_events, new_event_ids, log)
    write_outputs({"aircraft": aircraft, "part": parts, "flight": flights,
                   "maintenance_event": events, "part_request": requests}, log)


if __name__ == "__main__":
    main()
