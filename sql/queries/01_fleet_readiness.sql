-- Question 1: What share of the time was the fleet ready to fly?
-- readiness = (in-fleet hours - downtime hours) / in-fleet hours
-- Definitions: docs/domain-notes.md, section 2.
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
down AS (           -- clip each span to the aircraft's time in the fleet
    SELECT tail_number, sum(max(0, min(e, f_end) - max(s, f_start))) AS seconds
    FROM span JOIN fleet USING (tail_number) GROUP BY tail_number
)
SELECT count(*)                                              AS aircraft,
       round(sum(f_end - f_start) / 3600.0, 1)               AS in_fleet_hours,
       round(sum(coalesce(seconds, 0)) / 3600.0, 1)          AS downtime_hours,
       round(100.0 * (sum(f_end - f_start) - sum(coalesce(seconds, 0)))
             / nullif(sum(f_end - f_start), 0), 2)           AS readiness_percent
FROM fleet LEFT JOIN down USING (tail_number);
