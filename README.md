# Aircraft readiness: a synthetic data pipeline

**All data here is synthetic.** Every aircraft, part, flight and repair is invented by [`src/generate.py`](src/generate.py). Nothing describes a real aircraft or company.

This practice project invents a year of records for 12 aircraft and damages them on purpose. It then cleans them with Python and Pandas, loads them into a SQLite database, and answers five readiness questions in SQL.

**Headline answers for 2025** (from [`docs/query-results.txt`](docs/query-results.txt)):

- The fleet was ready to fly **93.73%** of the time.
- **FAKE-004** was down most often (20 episodes). **FAKE-009** lost the most hours (1,101.1).
- Planned inspections took the largest share of grounded hours (35.0%). Hydraulics was the largest breakdown cause (26.3%).
- One hydraulic part, the "Pretend squeeze pump", caused the most parts delay (1,199.6 hours).

## Terms

- **Grounded** or **down**: the aircraft cannot fly because of maintenance. One unbroken stretch is an *episode*.
- **Readiness rate**: the share of in-fleet hours when aircraft were not down.
- **MTTR** (mean time to repair): average hours to fix an unscheduled grounding, leaving out waits for parts.
- **Mean time between unscheduled groundings**: flight hours divided by the number of unscheduled groundings.

Full definitions and sources are in [`docs/domain-notes.md`](docs/domain-notes.md).

## Architecture

```mermaid
flowchart LR
    G["generate.py<br/>invents and damages data"] --> R["data/raw/*.csv"]
    R --> C["clean.py<br/>repairs or rejects"]
    C --> K["data/clean/*.csv"]
    C --> L["Logs: repairs,<br/>rejections, warnings"]
    K --> D["load.py"]
    S["sql/schema.sql"] --> D
    D --> DB[("data/readiness.db")]
    DB --> Q["sql/queries/<br/>five questions"]
    Q --> A["docs/query-results.txt"]
    T["tests/"] -. check .-> C
    T -. check .-> D
    T -. check .-> S
    T -. check .-> Q
```

The random seed is fixed, so every run gives the same data. The loader builds the database in a temporary folder and checks it before replacing the old one, so a failed load leaves the old database untouched.

## How to run

You need Python with `pandas` and `pytest`. No package versions are pinned. The last saved test run used Python 3.13.18 and pytest 9.1.1.

Python's built-in SQLite must be **3.38 or newer**, because the queries use `unixepoch()`. To check:

```
python -c "import sqlite3; print(sqlite3.sqlite_version)"
```

Then, from the project folder, in this order:

```
python src/run_pipeline.py           # generate, clean, load
python sql/queries/run_queries.py    # print and save the answers
python -B -m pytest tests            # run the tests
```

The last saved run passed all 291 tests ([`docs/test-results.txt`](docs/test-results.txt)).

## Data model

| Table | One row is |
|---|---|
| `aircraft` | An aircraft and its time in the fleet |
| `flight` | A completed flight |
| `maintenance_event` | One maintenance job, with one main reason |
| `part` | A type of part |
| `part_request` | A request for one type of part, for one job |

An aircraft has many flights and many maintenance events. An event can have many part requests, each for one type of part. See [`docs/data-model.md`](docs/data-model.md) for the reasoning.

## Key decisions

| Decision | Rejected alternative | Why, and the cost |
|---|---|---|
| Calculate downtime from event times | A downtime table | Stored copies could disagree. Queries must merge overlapping events instead. |
| Keep fixed lists, such as reasons, in `CHECK` rules (tests the database applies to each row) | A lookup table for each list | Fewer tables and joins. Adding a reason means rebuilding the table. |
| Repair a value only when the answer is certain; otherwise reject the row and log why | Guessing | `03/04/2025` could be March or April. Rejecting loses some real data. |
| Leave parts waits out of MTTR | Dividing all downtime by repairs | Slow repairs and slow supply show up separately. It assumes work stops during a wait. |
| Report mean time between unscheduled groundings | Calling it MTBF (mean time between failures) | MTBF counts all failures. This counts only unscheduled groundings, so the two are not comparable. |

In the current data, cleaning rejected 159 rows, 110 of them flights ([`data/clean/cleaning_log.csv`](data/clean/cleaning_log.csv)). The cleaner also warns when one event or one flight causes five or more flights to be rejected, because a missing or wrong end time is the likely cause.

## Sample results

All figures are from [`docs/query-results.txt`](docs/query-results.txt).

**Down most often** (top three of 12)

| Aircraft | Episodes | Hours down | Readiness | Main breakdown |
|---|---|---|---|---|
| FAKE-004 | 20 | 778.6 | 91.1% | hydraulics |
| FAKE-009 | 16 | 1,101.1 | 87.4% | hydraulics |
| FAKE-008 | 13 | 437.0 | 95.0% | structure |

**Parts causing the most delay** (top three of 12)

| Part | Requests | Total delay (hours) | Average (hours) |
|---|---|---|---|
| Pretend squeeze pump | 11 | 1,199.6 | 109.1 |
| Pretend leg spring | 6 | 399.6 | 66.6 |
| Pretend turbine whisk | 4 | 248.9 | 62.2 |

**Repairs:** MTTR was 17.5 hours, but the average unscheduled grounding lasted 46.5 hours. The other 29.0 hours were spent waiting for parts. Mean time between unscheduled groundings was 103.4 flight hours.

## How sub-agents were used

A sub-agent is a separate AI assistant given one narrow job. [`.claude/agents/`](.claude/agents/) holds five role files:

| Role | Job |
|---|---|
| `domain-researcher` | Defined the terms |
| `data-modeler` | Designed the schema |
| `pipeline-builder` | Wrote the Python in `src/` |
| `reviewer` | Looked for bugs and wrote the tests |
| `docs-writer` | Wrote this README |

- **The tool limits were instructions, not enforced.** The cloud session did not load the custom agents by name. Each role was run as a general-purpose agent told to follow its role file.
- **The main session wrote the SQL queries**, not a sub-agent.
- **Review found real bugs.** The first review found five and the second found three more. All eight were fixed ([`docs/review.md`](docs/review.md)).
- **A person, the student running the project, approved each step** before the next began.

## Known limitations

- **The results say nothing about real aircraft.** Patterns such as less reliable aircraft and slow parts were built into the data.
- **Readiness reads slightly high.** It is 93.73%, against 93.57% in the undamaged data, because rejected events take real downtime with them ([`docs/review.md`](docs/review.md)).
- **MTTR reads about two hours high.** It is 17.5 hours, against 15.5 in the undamaged data. The main cause is rejected part requests: their waiting time is counted as repair time. For the same reason, total parts delay reads low (2,754 hours against 2,984). The top two parts are the same either way ([`docs/review.md`](docs/review.md)).
- **Some errors cannot be detected.** Six flights were deliberately filed under the wrong aircraft. Four were rejected because they overlapped other flights. Two remain in the database.
- **One broken duplicate of an aircraft row removes that aircraft and all its records**, without a warning. In a trial this removed 307 good flights. The rejections are logged in `rejected_rows.csv`. This is a known limit that was left in place.
- **The period is fixed.** Calendar year 2025 is written into each query, and other periods are untested.
- **Short date mistakes give no warning.** A landing recorded one or two days late can still get good flights rejected.

[`docs/review.md`](docs/review.md) lists the smaller gaps, such as part names that differ only by capital letters counting as two parts.
