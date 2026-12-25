# Data model

The database has five tables, defined in [`sql/schema.sql`](../sql/schema.sql). They store facts (when things happened). Results such as readiness rate are calculated from those facts, using the definitions in [`domain-notes.md`](domain-notes.md).

**Terms:** a *primary key* (PK) uniquely identifies a row. A *foreign key* (FK) holds another table's primary key, linking the rows. A *constraint* is a rule the database checks on every write. *NULL* means "no value".

## Diagram

`1 ──< many` means one row on the left can link to zero or more on the right.

```
aircraft ──< flight
    │
    └──────< maintenance_event ──< part_request >── part
```

## Tables

| Table | One row means | Why it exists |
|---|---|---|
| `aircraft` | One invented aircraft and its stay in the fleet | Gives in-fleet hours, the bottom half of the readiness rate |
| `flight` | One completed flight | Gives flight hours for mean time between unscheduled groundings |
| `maintenance_event` | One job on one aircraft, with one main reason | Gives downtime, episodes, reasons and repair time |
| `part` | One type of part, not a physical item | Keeps each name and category in one place |
| `part_request` | One request for one part type, for one event | Gives parts delay, and the waiting time MTTR leaves out |

`part_request` also solves a relationship problem. One event can need many part types, and one part type is used on many events. That is *many-to-many*, which needs a table in the middle. If a part is cancelled and reordered, that is two rows.

## How special cases are stored

| Case | Stored as |
|---|---|
| Event still open | `ended_at` is NULL |
| Work that did not ground the aircraft | `is_grounding` is 0 |
| Part not arrived, still wanted | `arrived_at` and `cancelled_at` are both NULL |
| Part request cancelled | `cancelled_at` is set, `arrived_at` is NULL |
| Aircraft still in the fleet | `left_fleet_at` is NULL |

We never use a pretend date such as 9999-12-31, because it could slip into a calculation as a huge duration.

An event that ended *after* the reporting period also counts as open for that period. Queries must work that out, because the period is chosen at query time and not stored.

## Decisions and rejected alternatives

**Downtime is calculated, not a table.** For a grounding event, `started_at` is when the aircraft was grounded and `ended_at` is when it returned to service. A downtime table would repeat those times, and the copies could disagree. *Cost:* queries must merge overlapping events, and we cannot record work starting at a different time from the grounding. No metric needs that difference.

**Times are UTC text, like `2025-01-31T08:00:00Z`.** The `Z` means UTC. Every time column rejects other formats and impossible dates. This is readable and sorts in time order. *Rejected:* Unix time (seconds since 1970), which makes subtraction easier but is hard to read.

**Fixed lists are CHECK rules.** These cover maintenance type, reason and part category. *Rejected:* a small lookup table for each list, which would make adding a value easier but adds joins and tables. *Cost:* SQLite cannot edit a CHECK in place, so a new reason means rebuilding the table.

**Aircraft and parts use readable fake IDs as keys.** `FAKE-001` and `FAKE-P001` are required patterns, so a real-looking ID is rejected. *Rejected:* meaningless numbers, which suit IDs that might change. Ours will not.

**Tables are `STRICT`.** Normally SQLite would store the text "two" in a number column. `STRICT` stops that, but needs SQLite 3.37 or newer.

## What the database cannot enforce by itself

**Foreign keys are off by default.** SQLite checks them only on a connection that has run `PRAGMA foreign_keys = ON;`. Loading the schema does not switch them on for later connections. The pipeline must run it on every connection, and a test should confirm it.

A CHECK sees only one row, so rules comparing rows or tables need the pipeline or tests:

1. An aircraft's flights do not overlap each other.
2. An aircraft does not fly during a grounding event.
3. Flights fall inside the aircraft's time in the fleet.
4. The same event is not loaded twice under different `event_id` values. Two similar events can be genuine, so the database allows them.
5. No recorded time is later than the moment the data was produced.
6. Model and part names are invented. The database only checks that they are not blank.

*Triggers* (code the database runs on each write) could enforce some of these. We rejected them because hidden logic is harder to follow and test.

These look odd but are **valid**, so the pipeline should not "fix" them:

- Overlapping maintenance events on one aircraft.
- A part requested before the event starts, or arriving after it ends. Metrics count only the wait inside the event.
- An event that began before the aircraft joined the fleet. Metrics count only in-fleet hours.

## Known limits

- An aircraft that leaves and rejoins the fleet cannot be represented.
- A request cannot arrive in several deliveries.
