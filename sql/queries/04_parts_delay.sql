-- Question 4: Which parts cause the most delay?
-- Delay = hours a grounded aircraft waited, from request until the part arrived.
-- If it never arrived, the wait ends at cancellation, return to service or period end.
-- Two parts awaited at once each get their full wait.
WITH period AS (
    SELECT unixepoch('2025-01-01T00:00:00Z') AS p_start,
           unixepoch('2026-01-01T00:00:00Z') AS p_end      -- not included
),
wait AS (           -- max(0, ...) stops a late request from giving a negative wait
    SELECT r.part_number,
           max(0, min(coalesce(unixepoch(r.arrived_at), unixepoch(r.cancelled_at), p_end),
                      coalesce(unixepoch(e.ended_at), p_end),
                      coalesce(unixepoch(a.left_fleet_at), p_end), p_end)
                  - max(unixepoch(r.requested_at), unixepoch(e.started_at),
                        unixepoch(a.joined_fleet_at), p_start)) AS seconds
    FROM part_request r
    JOIN maintenance_event e USING (event_id)
    JOIN aircraft a USING (tail_number)
    CROSS JOIN period
    WHERE e.is_grounding = 1
      AND unixepoch(r.requested_at) < p_end
      AND unixepoch(e.started_at) < p_end
      AND coalesce(unixepoch(e.ended_at), p_end) > p_start
)
SELECT p.part_number, p.part_name, p.category,
       count(*)                                   AS requests,
       sum(seconds > 0)                           AS requests_that_waited,
       round(sum(seconds) / 3600.0, 1)            AS total_delay_hours,
       round(sum(seconds) / 3600.0 / count(*), 1) AS average_delay_hours,
       round(max(seconds) / 3600.0, 1)            AS longest_delay_hours
FROM wait JOIN part p USING (part_number)
GROUP BY p.part_number
ORDER BY total_delay_hours DESC;
