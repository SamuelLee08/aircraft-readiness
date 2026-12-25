-- Schema for the synthetic aircraft-readiness database. All data is invented.
-- Explanation of every table and trade-off: docs/data-model.md
--
-- Requires SQLite 3.37 or newer (for STRICT tables, which enforce column types).
-- Load into an empty database: loading it twice fails on purpose.
--
-- TIME COLUMNS (names ending in _at) hold UTC text such as 2025-01-31T08:00:00Z.
-- Each has the check:  col IS strftime('%Y-%m-%dT%H:%M:%SZ', col)
-- which rebuilds the time and requires an identical result. It rejects other
-- formats and impossible dates such as 30 February. It uses IS rather than =
-- because a failed conversion gives NULL, and a CHECK that evaluates to NULL
-- passes. IS also lets optional columns stay NULL.
-- Fixed-width text sorts in time order, so < and > work.

-- Foreign keys are enforced only on connections that run this line.
-- Every program that writes to the database must run it after connecting.
PRAGMA foreign_keys = ON;

-- One row = one invented aircraft and its single stay in the fleet.
CREATE TABLE aircraft (
    tail_number     TEXT NOT NULL PRIMARY KEY
                    CHECK (tail_number GLOB 'FAKE-[0-9][0-9][0-9]'),
    model           TEXT NOT NULL CHECK (length(trim(model)) > 0),
    joined_fleet_at TEXT NOT NULL
                    CHECK (joined_fleet_at IS strftime('%Y-%m-%dT%H:%M:%SZ', joined_fleet_at)),
    left_fleet_at   TEXT  -- NULL = still in the fleet
                    CHECK (left_fleet_at IS strftime('%Y-%m-%dT%H:%M:%SZ', left_fleet_at)),
    CHECK (left_fleet_at > joined_fleet_at)
) STRICT;

-- One row = one completed flight.
CREATE TABLE flight (
    flight_id    INTEGER PRIMARY KEY,
    tail_number  TEXT NOT NULL REFERENCES aircraft (tail_number),
    took_off_at  TEXT NOT NULL
                 CHECK (took_off_at IS strftime('%Y-%m-%dT%H:%M:%SZ', took_off_at)),
    landed_at    TEXT NOT NULL
                 CHECK (landed_at IS strftime('%Y-%m-%dT%H:%M:%SZ', landed_at)),
    CHECK (landed_at > took_off_at),
    UNIQUE (tail_number, took_off_at)
) STRICT;

-- One row = one maintenance job on one aircraft, with one main reason.
-- For a grounding event, started_at is when the aircraft was grounded and
-- ended_at is when it returned to service. Otherwise they are the work times.
CREATE TABLE maintenance_event (
    event_id         INTEGER PRIMARY KEY,
    tail_number      TEXT NOT NULL REFERENCES aircraft (tail_number),
    maintenance_type TEXT NOT NULL
                     CHECK (maintenance_type IN ('scheduled', 'unscheduled')),
    reason           TEXT NOT NULL
                     CHECK (reason IN ('planned inspection', 'engine', 'hydraulics',
                                       'electrical', 'landing gear', 'avionics',
                                       'structure')),
    is_grounding     INTEGER NOT NULL CHECK (is_grounding IN (0, 1)),  -- 1 = could not fly
    started_at       TEXT NOT NULL
                     CHECK (started_at IS strftime('%Y-%m-%dT%H:%M:%SZ', started_at)),
    ended_at         TEXT  -- NULL = still open
                     CHECK (ended_at IS strftime('%Y-%m-%dT%H:%M:%SZ', ended_at)),
    CHECK (ended_at > started_at),
    -- A planned inspection is scheduled by definition.
    CHECK (reason <> 'planned inspection' OR maintenance_type = 'scheduled')
) STRICT;

-- One row = one type of part (a catalogue entry, not a physical item).
CREATE TABLE part (
    part_number TEXT NOT NULL PRIMARY KEY
                CHECK (part_number GLOB 'FAKE-P[0-9][0-9][0-9]'),
    part_name   TEXT NOT NULL UNIQUE CHECK (length(trim(part_name)) > 0),
    category    TEXT NOT NULL
                CHECK (category IN ('engine', 'hydraulics', 'electrical',
                                    'landing gear', 'avionics', 'structure'))
) STRICT;

-- One row = one request for one type of part, made for one maintenance event.
-- An event can have none, one or many. The whole quantity arrives together.
CREATE TABLE part_request (
    request_id   INTEGER PRIMARY KEY,
    event_id     INTEGER NOT NULL REFERENCES maintenance_event (event_id),
    part_number  TEXT NOT NULL REFERENCES part (part_number),
    quantity     INTEGER NOT NULL CHECK (quantity > 0),
    requested_at TEXT NOT NULL
                 CHECK (requested_at IS strftime('%Y-%m-%dT%H:%M:%SZ', requested_at)),
    arrived_at   TEXT  -- NULL = has not arrived
                 CHECK (arrived_at IS strftime('%Y-%m-%dT%H:%M:%SZ', arrived_at)),
    cancelled_at TEXT  -- NULL = not cancelled
                 CHECK (cancelled_at IS strftime('%Y-%m-%dT%H:%M:%SZ', cancelled_at)),
    -- Equal times are allowed: a part already on the shelf has no wait.
    CHECK (arrived_at >= requested_at),
    CHECK (cancelled_at >= requested_at),
    CHECK (arrived_at IS NULL OR cancelled_at IS NULL),
    -- To ask for more at the same moment, raise the quantity.
    UNIQUE (event_id, part_number, requested_at)
) STRICT;

-- Indexes for foreign keys not already covered by a UNIQUE rule above.
CREATE INDEX idx_event_aircraft_start ON maintenance_event (tail_number, started_at);
CREATE INDEX idx_request_part ON part_request (part_number);
