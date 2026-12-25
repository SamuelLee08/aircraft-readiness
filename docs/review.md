# Review of `sql/` and `src/` (Step 4)

*This part is the first review, kept as written. For the current state, see [Second review](#second-review).*

**Result:** 165 tests, 155 pass, 10 fail. The failures come from 5 bugs, all in cleaning. **None changes today's database**; they affect future input. Full output: [`test-results-before-fixes.txt`](test-results-before-fixes.txt). Run with `python -B -m pytest tests`.

I found no bug in `schema.sql` or `load.py`. A fresh run reproduced every data file and the database byte for byte. Separate SQL checks found no overlapping flights, flights during groundings or orphans.

## Bugs (each has a failing test)

All belong to **pipeline-builder**.

### 1. High: the cleaner crashes when there is nothing to fix
- **Where:** `src/clean.py:330-332`.
- **Evidence:** with no repairs, or no rejected rows, it stops with `KeyError: 'source_table'`. An empty list makes a table with no columns.
- **Impact:** perfectly clean data cannot be processed. The crash comes after the table files are written but before `warnings.csv`, so an old warning file stays beside new data.
- **Fix:** give both tables their column names even when empty.

### 2. Medium: a table with only a header row crashes the cleaner
- **Where:** `src/clean.py:154` crashes first; `:184` has the same weakness.
- **Evidence:** an empty flight, event or part-request file gives `AttributeError`. A fleet with no part requests is valid.
- **Fix:** keep columns as text when empty; build the keys without `apply`.

### 3. Medium: one odd row can block the whole load
- **Where:** `src/clean.py:41-42` and `:112`.
- **Evidence:** three values pass cleaning, then the database refuses them and nothing loads: year `0202`, digits from another alphabet (`\d` matches them), and a 20-digit ID. Separately, year `0001` with a `+02:00` offset crashes the cleaner. `clean.py` promises "rows the database will accept".
- **Impact:** the old database is kept, so nothing is corrupted, but no new data gets in.
- **Fix:** use `[0-9]`, limit ID and quantity length, and reject implausible years.

### 4. Medium: some ID conflicts are missed
- **Where:** `src/clean.py:253`, which runs before `drop_repeated_ids`.
- **Evidence:** the policy (line 10) is "Same ID, different facts: reject all copies". If one copy is also broken, such as landing before takeoff, it is removed first. The other then looks unique and is kept.
- **Impact:** a doubtful row is loaded with no sign of the conflict. No row in today's data is affected.
- **Fix:** compare IDs before rejecting bad cells. If the current order is intended, change the written policy instead.

### 5. Low: wrong line numbers after a blank line
- **Where:** `src/clean.py:250`, `src/common.py:45`.
- **Evidence:** pandas skips blank lines, so a bad row on line 4 is logged as line 3.
- **Fix:** read with `skip_blank_lines=False`.

## Gaps and design choices (no rule broken, so no failing test)

| Severity | Gap | Suggested owner |
|---|---|---|
| Medium | **One flight with a wrong landing date can remove many good flights, with no warning.** In a trial, a 28-day "flight" got 27 good flights rejected. The new warning covers only maintenance events. A 42-day flight that overlaps nothing is accepted. Today's longest flight is 4.5 hours. | pipeline-builder; the user decides whether to warn |
| Medium | **Rejecting events makes readiness look better.** This affects today's data: 6,229.75 downtime hours are loaded, against 6,383.25 in the undamaged data. Readiness reads 93.73% instead of 93.57%. Rejecting is the agreed policy, but reports should say so. | docs-writer |
| Low | **An event can fall wholly outside an aircraft's time in the fleet.** It adds no downtime but could count in MTTR and mean time between unscheduled groundings. None today. | domain-researcher to define, then pipeline-builder |
| Low | **A line cut short before the end time is read as "still open".** The five-flight warning may catch it. | pipeline-builder |
| Low | **An open event re-sent as closed under a new ID keeps both versions.** The aircraft then looks grounded until the as-of time. The warning catches it if five or more flights are rejected. | pipeline-builder |
| Low | `25/03/2025` is rejected as "ambiguous", though only March fits. Safe but mislabelled. | pipeline-builder |
| Low | Part names differing only by case count as two parts. | data-modeler |

**For Step 5:** a part request may start after its event has ended. None do today, but queries should stop such waits becoming negative.

## Can the tests fail?

I broke a temporary copy in 19 ways, such as ignoring time-zone offsets, turning foreign keys off, swapping rule order and changing the warning from 5 flights to 6. The first round missed one: ignoring the result of the final foreign-key check in `load.py`. I added a test, and now every break is noticed.

I also tried fixes for all five bugs in that copy. All 165 tests passed and the database stayed the same, so the failing tests are fair.

## Claims checked

- "A genuine event never rejects more than 1 flight": true.
- "Blanking an end time rejects 5 or more for 148 of 149 events": true. But 5 was tuned on this data.

## Not checked

- Large files, other SQLite, pandas or Python versions, or two runs at once.
- Files that are not UTF-8 or have missing columns. A row with an extra cell stops the run with a pandas error.
- Whether the simulated numbers are realistic.
- The six flights given another real aircraft's tail number. Only those that clash with something can be caught.

## Second review

Covers the fixes in `src/clean.py` and `src/common.py`, and the five queries in `sql/queries/`.

**Result:** 291 tests, 288 pass, 3 fail. **None of the three failures affects today's answers.** I recalculated all five queries' main figures separately in Python, and they match `query-results.txt` (one total, exactly 119.85 hours, rounds to 119.8 there and 119.9 in mine). Full output: [`test-results.txt`](test-results.txt).

### The five earlier bugs

| Bug | Status |
|---|---|
| 1. Crash when nothing needs fixing | Fixed |
| 2. Crash on a table with only a header | Fixed |
| 3. One odd row blocks the load | Fixed |
| 4. Missed ID conflicts | Fixed |
| 5. Wrong line numbers after a blank line | Fixed, but the fix caused finding A |

The gap about one long flight is closed too: it now gives a warning. In 1,500 random trials, the warning always named the right flights with the right counts.

Three older tests failed because `warnings.csv` gained a `flight_id` column. That change was intended, so I updated the expected text. The tests still compare it exactly.

### New bugs (each has a failing test)

| | Severity | Where | Problem | Fix | Owner |
|---|---|---|---|---|---|
| A | Low | `src/common.py:47` | A blank line before the header stops the cleaner with a `TypeError` that names no file. This input worked before the fix. Nothing is written. | Stop with a message naming the file, or skip leading blank lines while keeping line numbers right | pipeline-builder |
| B | Low | `02_down_most_often.sql`, `by_reason` | An aircraft that was down only before 2025 still gets a main cause and main breakdown, with 0.0 hours. | Leave out reasons with 0 hours | main session |
| C | Low | `05_repair_and_reliability.sql`, `flown` | With no flights, flight hours and mean time between unscheduled groundings are blank. They should be 0. | `coalesce(sum(...), 0)` | main session |

In a temporary copy, trial fixes for all three made every test pass and left the query answers unchanged.

### Gaps and design choices (no failing test)

| Severity | Gap | Suggested owner |
|---|---|---|
| Medium | **One broken copy of an aircraft row removes everything about that aircraft, without a warning.** Adding a copy of FAKE-004 with no model removed 307 good flights, 26 events and 15 part requests. This follows the written policy, but is only visible in `rejected_rows.csv`. Consider a warning. | The user decides; then pipeline-builder |
| Low | **Events outside an aircraft's time in the fleet are counted unevenly.** Query 2 counts an episode with 0 hours, query 5 counts a grounding, and query 3 leaves it out. None today. | domain-researcher to define |
| Low | Query 4 also limits waits to the aircraft's time in the fleet. That is sensible, but the parts-delay definition does not say so. No effect today. | domain-researcher |
| Low | In query 4, a wait that finished before 2025 still counts as a request if its event runs into 2025. This lowers the average delay. | main session |
| Low | `run_queries.py:15` creates an empty `readiness.db` if the file is missing, then fails with "no such table". | main session |
| Low | `1950-01-01T00:00:00+02:00` passes the year limit but becomes 1949 in UTC. The database accepts it. | pipeline-builder |

**Part names and conflicting requests are checked after broken rows are removed.** I accept this. These rows have different IDs, so the written rule about copies of one ID does not apply, and the broken row is still logged. The policy text should say so.

### Can the new tests fail?

I broke a temporary copy in 23 ways. All but three were noticed. One of the three showed a missing test for query 3, which I added; that break is now caught. The other two cannot change any answer.

### Not checked

- Reporting periods other than 2025, which is written separately into each query.
- Files with extra cells, missing columns or line breaks inside a cell.
- Whether 5 is the right warning limit for other data. A landing 1 or 2 days late gives no warning.

**Follow-up (added by the main session, not the reviewer):** findings A, B and C were fixed after this review. The full suite was then re-run; see [`test-results.txt`](test-results.txt).

`run_queries.py` also now stops with a clear message when the database file is missing.

**Effect of cleaning on the answers (main session).** The same queries, run on the generator's data before damage:

| Measure | Database | Undamaged data |
|---|---|---|
| Readiness | 93.73% | 93.57% |
| MTTR (hours) | 17.5 | 15.5 |
| Average parts wait (hours) | 29.0 | 29.9 |
| Mean time between unscheduled groundings (flight hours) | 103.4 | 100.5 |
| Total parts delay (hours) | 2,754 | 2,984 |
