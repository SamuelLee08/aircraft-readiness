-- Question 3: What grounds the fleet, and is it planned or a surprise?
-- Hours are per event and NOT merged, so they can add up to more than the
-- downtime in question 1: two reasons can be true at the same time.
WITH period AS (
    SELECT unixepoch('2025-01-01T00:00:00Z') AS p_start,
           unixepoch('2026-01-01T00:00:00Z') AS p_end      -- not included
),
clipped AS (        -- keep only hours inside the period and the aircraft's fleet time
    SELECT reason, maintenance_type,
           min(coalesce(unixepoch(ended_at), p_end), coalesce(unixepoch(left_fleet_at), p_end), p_end)
           - max(unixepoch(started_at), unixepoch(joined_fleet_at), p_start) AS seconds
    FROM maintenance_event JOIN aircraft USING (tail_number) CROSS JOIN period
    WHERE is_grounding = 1
)
SELECT maintenance_type, reason,
       count(*)                                              AS groundings,
       round(sum(seconds) / 3600.0, 1)                       AS grounded_hours,
       round(sum(seconds) / 3600.0 / count(*), 1)            AS average_hours,
       round(100.0 * sum(seconds) / sum(sum(seconds)) OVER (), 1) AS percent_of_hours
FROM clipped
WHERE seconds > 0
GROUP BY maintenance_type, reason
ORDER BY grounded_hours DESC;
