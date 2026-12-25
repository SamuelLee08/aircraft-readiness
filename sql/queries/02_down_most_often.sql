-- Question 2: Which aircraft are down most often, and why?
-- "Most often" = number of separate down episodes that began in the period.
-- main_cause = the reason with the most grounded hours on that aircraft.
-- main_breakdown = the same, looking only at unscheduled groundings.
WITH period AS (
    SELECT unixepoch('2025-01-01T00:00:00Z') AS p_start,
           unixepoch('2026-01-01T00:00:00Z') AS p_end      -- not included
),
fleet AS (          -- the part of the period each aircraft belonged to the fleet
    SELECT tail_number,
           max(unixepoch(joined_fleet_at), p_start) AS f_start,
           min(coalesce(unixepoch(left_fleet_at), p_end), p_end) AS f_end
    FROM aircraft, period
    WHERE unixepoch(joined_fleet_at) < p_end
      AND coalesce(unixepoch(left_fleet_at), p_end) > p_start
),
grounding AS (      -- an open event counts up to the end of the period
    SELECT tail_number, unixepoch(started_at) AS s,
           coalesce(unixepoch(ended_at), p_end) AS e
    FROM maintenance_event, period
    WHERE is_grounding = 1 AND unixepoch(started_at) < p_end
),
-- Merge overlapping events so no hour counts twice ("gaps and islands"):
-- a new span begins when an event starts after every earlier one has ended.
marked AS (
    SELECT *, max(e) OVER (PARTITION BY tail_number ORDER BY s, e
                           ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS latest_end
    FROM grounding
),
numbered AS (
    SELECT *, sum(latest_end IS NULL OR s > latest_end)
                  OVER (PARTITION BY tail_number ORDER BY s, e ROWS UNBOUNDED PRECEDING) AS span_no
    FROM marked
),
span AS (
    SELECT tail_number, span_no, min(s) AS s, max(e) AS e
    FROM numbered GROUP BY tail_number, span_no
),
per_aircraft AS (
    SELECT tail_number, f_start, f_end,
           count(CASE WHEN s >= p_start THEN 1 END) AS episodes,
           coalesce(sum(max(0, min(e, f_end) - max(s, f_start))), 0) AS seconds
    FROM fleet CROSS JOIN period LEFT JOIN span USING (tail_number)
    GROUP BY tail_number
),
by_reason AS (      -- not merged: two reasons can be true at once
    SELECT tail_number, reason, maintenance_type,
           sum(max(0, min(coalesce(unixepoch(ended_at), p_end), f_end)
                      - max(unixepoch(started_at), f_start))) AS seconds
    FROM maintenance_event JOIN fleet USING (tail_number) CROSS JOIN period
    WHERE is_grounding = 1 AND unixepoch(started_at) < p_end
    GROUP BY tail_number, reason, maintenance_type
    HAVING seconds > 0      -- a reason with no hours in the period is not a cause
),
cause AS (
    SELECT tail_number, reason, sum(seconds) AS seconds,
           row_number() OVER (PARTITION BY tail_number ORDER BY sum(seconds) DESC, reason) AS place
    FROM by_reason GROUP BY tail_number, reason
),
breakdown AS (
    SELECT tail_number, reason, seconds,
           row_number() OVER (PARTITION BY tail_number ORDER BY seconds DESC, reason) AS place
    FROM by_reason WHERE maintenance_type = 'unscheduled'
)
SELECT p.tail_number, p.episodes,
       round(p.seconds / 3600.0, 1)                                   AS downtime_hours,
       round(100.0 * (1 - 1.0 * p.seconds / (p.f_end - p.f_start)), 1) AS readiness_percent,
       c.reason AS main_cause,     round(c.seconds / 3600.0, 1)        AS main_cause_hours,
       b.reason AS main_breakdown, round(b.seconds / 3600.0, 1)        AS main_breakdown_hours
FROM per_aircraft p
LEFT JOIN cause c     ON c.tail_number = p.tail_number AND c.place = 1
LEFT JOIN breakdown b ON b.tail_number = p.tail_number AND b.place = 1
ORDER BY p.episodes DESC, p.seconds DESC;
