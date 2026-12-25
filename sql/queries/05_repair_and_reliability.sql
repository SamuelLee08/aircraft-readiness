-- Question 5: How long do repairs take, and how far apart are breakdowns?
-- MTTR  = average hours to fix an unscheduled grounding, without waiting for parts.
-- Mean time between unscheduled groundings = flight hours / unscheduled groundings
-- (see docs/domain-notes.md: this is not MTBF).
WITH period AS (
    SELECT unixepoch('2025-01-01T00:00:00Z') AS p_start,
           unixepoch('2026-01-01T00:00:00Z') AS p_end      -- not included
),
repair AS (         -- unscheduled groundings that returned to service in the period
    SELECT event_id, unixepoch(started_at) AS s, unixepoch(ended_at) AS e
    FROM maintenance_event, period
    WHERE is_grounding = 1 AND maintenance_type = 'unscheduled'
      AND unixepoch(ended_at) >= p_start AND unixepoch(ended_at) < p_end
),
wait AS (           -- each wait, limited to the time inside its event
    SELECT event_id, max(unixepoch(requested_at), s) AS ws,
           min(coalesce(unixepoch(arrived_at), unixepoch(cancelled_at), e), e) AS we
    FROM part_request JOIN repair USING (event_id)
),
-- Waits can overlap, so merge them. Each wait adds only the time after the
-- latest end already covered.
covered AS (
    SELECT event_id, ws, we,
           max(we) OVER (PARTITION BY event_id ORDER BY ws, we
                         ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS latest_end
    FROM wait WHERE we > ws
),
waited AS (
    SELECT event_id, sum(max(0, we - max(ws, coalesce(latest_end, ws)))) AS seconds
    FROM covered GROUP BY event_id
),
repairs AS (
    SELECT count(*) AS n, avg(e - s) AS down, avg(e - s - coalesce(seconds, 0)) AS hands_on
    FROM repair LEFT JOIN waited USING (event_id)
),
flown AS (
    SELECT coalesce(sum(unixepoch(landed_at) - unixepoch(took_off_at)), 0) AS seconds
    FROM flight, period
    WHERE unixepoch(took_off_at) >= p_start AND unixepoch(took_off_at) < p_end
),
broke AS (
    SELECT count(*) AS n FROM maintenance_event, period
    WHERE is_grounding = 1 AND maintenance_type = 'unscheduled'
      AND unixepoch(started_at) >= p_start AND unixepoch(started_at) < p_end
)
SELECT repairs.n                              AS repairs_finished,
       round(hands_on / 3600.0, 1)            AS mttr_hours,
       round(down / 3600.0, 1)                AS average_hours_down,
       round((down - hands_on) / 3600.0, 1)   AS average_parts_wait,
       broke.n                                AS unscheduled_groundings,
       round(flown.seconds / 3600.0, 1)       AS flight_hours,
       round(flown.seconds / 3600.0 / nullif(broke.n, 0), 1) AS flight_hours_between_groundings
FROM repairs, flown, broke;
