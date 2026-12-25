# Domain notes: aircraft maintenance and readiness

All aircraft, parts and numbers here are invented. Numbers in [brackets] point to the sources at the end.

## 1. Key concepts

**Downtime** is time an aircraft cannot fly because of maintenance. The aircraft is then "grounded". Some work, such as fixing a reading light, may not ground it.
*Example: grounded 08:00 Monday to 08:00 Wednesday = 48 hours down.*

**Readiness rate** is the share of time aircraft were able to fly. It is a loose term with several relatives:

| Term | Meaning | Difference |
|---|---|---|
| Mission capable rate | Percentage of time an aircraft held by a squadron can fly and perform at least one mission [1] | Military; leaves out aircraft held by a depot (heavy-repair facility) [1] |
| Availability | Varies. The US Air Force measure is a number of aircraft available [1]; engineers use a probability of working when needed [2] | Check the definition each time |
| Dispatch reliability | Percentage of flights leaving within a set margin of schedule, such as 15 minutes [3] | Counts flights, not hours |

*Example: 2 aircraft × 720 hours = 1,440 hours. One is down 72 hours. Readiness = (1,440 − 72) / 1,440 = 95%.*

**Scheduled maintenance** is work done to a planned schedule, such as an inspection due every 100 flight hours. **Unscheduled maintenance** is unforeseen work, such as a pump failure [4].
*Example: 2 scheduled and 3 unscheduled jobs: 3 / 5 = 60% unscheduled.*

**Flight hours** here means time from leaving the ground to touching down, which US rules call "time in service" for maintenance records. "Flight time" for pilots is different: it also includes taxiing [5].
*Example: takeoff 10:00, landing 12:30 = 2.5 flight hours.*

**Parts delay** is time a grounded aircraft waits for a part.
*Example: down 40 hours, 30 of them waiting for a pump. Parts delay = 30 hours.*

**Mean time to repair (MTTR)** is the average time to fix a failure. Sources disagree on the clock: one divides total downtime by failures [6], while others leave out parts and administrative waiting [2][7].
*Example: jobs of 40, 6 and 8 hours down; the first includes 30 hours waiting. Repair times are 10, 6 and 8, so MTTR = 24 / 3 = 8 hours. Including the wait gives 54 / 3 = 18 hours.*

**Mean time between failures (MTBF)** is operating time divided by number of failures [6]. Higher is better.
*Example: 300 flight hours and 3 failures = 100 flight hours.*

This project does not report MTBF. The standard formula counts all failures. Ours, **mean time between unscheduled groundings**, counts only unscheduled grounding events, so it usually reads higher and is not comparable with MTBF.
*Example: if only 2 of those 3 failures grounded the aircraft, mean time between unscheduled groundings = 300 / 2 = 150 flight hours.*

## 2. Definitions this project will use

These are project choices, not industry standards.

**Decisions**
- **(a) MTTR excludes time waiting for parts**, so slow repairs and slow supply show up separately.
- **(b) "Down most often" ranks by number of episodes**, with downtime hours shown beside it.
- **(c) Scheduled maintenance lowers readiness**, just as unscheduled maintenance does, whenever it grounds the aircraft.
- **(d) Our failure-spacing metric is named "mean time between unscheduled groundings", not MTBF**, because it counts only unscheduled grounding events.

**Shared rules**
- The **reporting period** includes its start instant and excludes its end instant. All times are in UTC (one worldwide clock), and durations are elapsed hours, including nights and weekends.
- **In-fleet hours** are the hours in the period when an aircraft belonged to the fleet. One that joins halfway through counts only from then.
- A **grounding event** is a maintenance event that stops the aircraft flying. It runs from "grounded" to "returned to service". If there is no return time, or it falls at or after the period end, the event is **open**.
- **Clipping** means counting only the hours inside the period and the aircraft's in-fleet time.
- **Merging** means combining overlapping or touching time spans so no hour counts twice.

| Metric | Exact definition |
|---|---|
| Downtime (per aircraft) | Clip all its grounding events, merge them, add up the hours |
| Down episodes | Number of merged spans whose true start is inside the period. Merge before clipping. A span carried over from earlier adds hours but not an episode |
| Fleet readiness rate | (Total in-fleet hours − total downtime) / total in-fleet hours. Add across aircraft first; do not average each aircraft's percentage |
| Downtime by reason | Clipped hours of each grounding event, totalled by reason, without merging |
| Unscheduled grounding count | Number of unscheduled grounding events that start in the period |
| MTTR | For unscheduled grounding events returned to service in the period: average of (full event hours − merged parts-wait hours within that event). Do not clip to the period |
| Mean time between unscheduled groundings | Fleet flight hours in the period / unscheduled grounding count. With a count of zero, report "no unscheduled groundings", not 0 |
| Parts delay (per part) | For each part request on a grounding event: hours from request to arrival, counting only hours inside that event and the period. Total by part type |

"Down most often" ranks by **episodes**, with downtime hours shown beside it because one long grounding can matter more than several short ones.

**Edge cases**
- **Overlap.** FAKE-001 has event A from day 1 00:00 to day 3 00:00, and event B from day 2 00:00 to day 4 00:00. Each is 48 hours, but merged downtime is 72 hours and one episode. By reason, the total is 96. That mismatch is expected: both reasons were true at once.
- **Open at period end.** Count downtime and parts delay up to the period end. Exclude the event from MTTR, because its final length is unknown. If unscheduled, it still adds to the unscheduled grounding count if it started in the period.
- **Started before the period.** Count only the hours inside it. The event does not add to this period's unscheduled grounding count, but if unscheduled it enters MTTR if it closes here.
- **Two parts awaited at once.** Each part gets its full wait, so part totals can exceed total waiting time. MTTR merges the waits first.
- **Part never arrived.** The wait ends at cancellation, return to service or period end, whichever is first.
- **Non-grounding work.** Keep it, but it adds no downtime, unscheduled grounding or parts delay.
- **Flight crossing the period boundary.** Assign all its hours to the period containing takeoff.

## 3. What data to track

| Track | Details | Question it answers |
|---|---|---|
| Aircraft | Fake tail number (its ID), fake model, date joined and left the fleet | Which aircraft? How many hours could it have been ready? |
| Flights | Aircraft, takeoff and landing times | How much was it used? (mean time between unscheduled groundings) |
| Maintenance events | Aircraft, scheduled or unscheduled, reason, whether it grounded the aircraft, start and finish | Why is it down? How long do repairs take? |
| Downtime | When grounded and when returned to service | Which aircraft are down most often? What is the readiness rate? |
| Part types | Fake part name and category | Which parts are involved? |
| Part requests | Maintenance event, part, quantity, times requested and arrived or cancelled | Which parts cause the most delay? |

Suggested reasons: *planned inspection, engine, hydraulics, electrical, landing gear, avionics (flight electronics), structure*.

Downtime could be stored separately or worked out from event times. That is the data-modeler's decision.

## 4. Assumptions and simplifications

These are ours, not sourced facts:
- An aircraft is either ready or down. Real operators also track partly capable aircraft.
- Scheduled maintenance counts as downtime, even overnight when no flight was planned.
- Heavy maintenance counts against readiness. The military measure in [1] leaves out depot-held aircraft, so our rate is not comparable.
- Work stops completely while waiting for a part. In reality, other work may continue, so our MTTR may be too low.
- Mean time between unscheduled groundings is not MTBF. The standard formula counts all failures; ours counts only unscheduled grounding events, so ours usually reads higher and is not comparable.
- Any unscheduled grounding counts in mean time between unscheduled groundings, even if no fault is found.
- Each event has one main reason.
- No staffing, cost, weather or stock levels.

## Sources opened

Read through a page-reading tool that returns extracts, not cover to cover.

1. US Government Accountability Office, GAO-23-106217: https://www.gao.gov/assets/gao-23-106217.pdf
2. NASA Kennedy Space Center, "Availability, What is it?": https://extapps.ksc.nasa.gov/Reliability/Documents/160727.1_Availability_What_is_it.pdf
3. Sofema (training company), dispatch reliability: https://sassofia.com/blog/measuring-aircraft-despatch-reliability/
4. US Federal Aviation Administration, AC 120-16E: https://www.faa.gov/documentLibrary/media/Advisory_Circular/AC_120-16E_CHG_1.pdf
5. US regulations, 14 CFR 1.1: https://www.law.cornell.edu/cfr/text/14/1.1
6. IBM, MTTR vs MTBF: https://www.ibm.com/think/topics/mttr-vs-mtbf
7. Wikipedia, Mean time to repair: https://en.wikipedia.org/wiki/Mean_time_to_repair
