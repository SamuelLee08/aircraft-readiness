"""The warnings for one event, or one flight, that rejects many flights.

The event has probably lost its end time; the flight probably has a wrong landing date."""
import clean

HEADER = "event_id,tail_number,started_at,is_open,flights_rejected,flight_id\n"
OPEN_EVENT = "2,FAKE-001,unscheduled,engine,1,2025-04-01T00:00:00Z,"


def april_flights(count):
    """One flight a day from 1 April, all after OPEN_EVENT starts."""
    return [f"{10 + day},FAKE-001,2025-04-{day:02}T08:00:00Z,2025-04-{day:02}T09:00:00Z"
            for day in range(1, count + 1)]


def test_four_flights_give_no_warning_and_a_header_only_file(project):
    project.run_clean(maintenance_event=[OPEN_EVENT], flight=april_flights(4))
    assert len(project.reasons("flight")) == 4  # still rejected
    assert (project.clean / "warnings.csv").read_text() == HEADER


def test_five_flights_give_a_warning(project, capsys):
    project.run_clean(maintenance_event=[OPEN_EVENT], flight=april_flights(5))
    assert (project.clean / "warnings.csv").read_text() == HEADER + "2,FAKE-001,2025-04-01T00:00:00Z,1,5,\n"
    assert "WARNING event 2 on FAKE-001" in capsys.readouterr().out  # printed as well as saved


def test_warning_changes_no_rows(project, monkeypatch):
    project.run_clean(maintenance_event=[OPEN_EVENT], flight=april_flights(5))
    with_warning = [project.rows(t) for t in ("flight", "maintenance_event", "rejected_rows")]
    monkeypatch.setattr(clean, "MANY_FLIGHTS_REJECTED", 999)
    clean.main()
    assert project.rows("warnings") == []
    assert [project.rows(t) for t in ("flight", "maintenance_event", "rejected_rows")] == with_warning


def test_closed_event_can_also_warn(project):
    """A wrong end date does the same damage as a missing one."""
    project.run_clean(maintenance_event=[OPEN_EVENT + "2025-05-01T00:00:00Z"], flight=april_flights(5))
    assert [(w["event_id"], w["is_open"]) for w in project.rows("warnings")] == [("2", "0")]


def test_two_events_on_the_same_flights_both_warn(project):
    """rejected_rows.csv names one event per flight; the warning must not hide the other."""
    project.run_clean(maintenance_event=[OPEN_EVENT, OPEN_EVENT.replace("2,", "3,", 1).replace("engine", "avionics")],
                      flight=april_flights(5))
    assert [w["event_id"] for w in project.rows("warnings")] == ["2", "3"]


def test_flights_spread_over_two_events_do_not_add_up(project):
    events = ["2,FAKE-001,scheduled,engine,1,2025-04-01T00:00:00Z,2025-04-04T00:00:00Z",   # flights of 1-3 April
              "3,FAKE-001,scheduled,engine,1,2025-04-04T00:00:00Z,2025-04-07T00:00:00Z"]   # flights of 4-6 April
    project.run_clean(maintenance_event=events, flight=april_flights(6))
    assert len(project.reasons("flight")) == 6
    assert project.rows("warnings") == []


def test_old_warning_is_replaced_on_the_next_run(project):
    project.run_clean(maintenance_event=[OPEN_EVENT], flight=april_flights(5))
    project.run_clean()
    assert (project.clean / "warnings.csv").read_text() == HEADER


# ------------------------------ One long flight ------------------------------

def july_flights(count):
    """One flight a day from 1 July, 08:00 to 09:00. No grounding is near them."""
    return [f"{10 + day},FAKE-001,2025-07-{day:02}T08:00:00Z,2025-07-{day:02}T09:00:00Z"
            for day in range(1, count + 1)]


def long_flight(last_day):
    """Takes off before the flight of 1 July and lands after the flight of last_day."""
    return f"50,FAKE-001,2025-07-01T07:00:00Z,2025-07-{last_day:02}T10:00:00Z"


def test_flight_overlapping_four_others_gives_no_warning(project):
    project.run_clean(flight=[*july_flights(5), long_flight(4)])
    assert set(project.reasons("flight")) == {"50", "11", "12", "13", "14"}  # still rejected
    assert (project.clean / "warnings.csv").read_text() == HEADER


def test_flight_overlapping_five_others_is_named_and_its_victims_are_not(project, capsys):
    """Exact text, so a second line blaming one of the five good flights would fail."""
    project.run_clean(flight=[*july_flights(6), long_flight(5)])
    assert (project.clean / "warnings.csv").read_text() == HEADER + ",FAKE-001,2025-07-01T07:00:00Z,,5,50\n"
    printed = [line for line in capsys.readouterr().out.splitlines() if "WARNING" in line]
    assert len(printed) == 1 and "flight 50 on FAKE-001" in printed[0]


def test_long_flight_is_named_even_if_a_victim_took_off_first(project):
    """Flight 50 leaves at 08:30 on 1 July, while flight 11 is still in the air."""
    project.run_clean(flight=[long_flight(5).replace("T07:00", "T08:30"), *july_flights(5)])
    assert [(w["flight_id"], w["flights_rejected"]) for w in project.rows("warnings")] == [("50", "5")]


def test_only_real_overlaps_on_the_same_aircraft_are_counted(project):
    """Four overlap. A fifth only touches (it lands as 50 takes off), and a sixth is another aircraft's."""
    project.run_clean(aircraft=["FAKE-003,Pretend Teapot,2022-01-01T00:00:00Z,"],
                      flight=[*july_flights(4), long_flight(4),
                              "60,FAKE-001,2025-07-01T06:00:00Z,2025-07-01T07:00:00Z",
                              "61,FAKE-003,2025-07-02T08:00:00Z,2025-07-02T09:00:00Z"])
    assert project.ids("flight") == ["1", "60", "61"]
    assert project.rows("warnings") == []


def test_flight_warning_changes_no_rows(project, monkeypatch):
    project.run_clean(flight=[*july_flights(5), long_flight(5)])
    assert len(project.rows("warnings")) == 1
    names = ("flight", "maintenance_event", "part_request", "rejected_rows", "repaired_cells", "cleaning_log")
    with_warning = [(project.clean / f"{name}.csv").read_bytes() for name in names]
    monkeypatch.setattr(clean, "MANY_FLIGHTS_REJECTED", 999)
    clean.main()
    assert project.rows("warnings") == []
    assert [(project.clean / f"{name}.csv").read_bytes() for name in names] == with_warning
