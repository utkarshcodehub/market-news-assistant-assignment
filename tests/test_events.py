"""The reducer is a pure function, so these tests need no database."""
from app.events import build_events, day_of


def item(aid, when, ticker="T", etype="recall", value=None, cue="report", quote="q"):
    return {"article_id": aid, "published_at": when,
            "finding": {"ticker": ticker, "event_type": etype, "value": value, "cue": cue, "sentiment": "neutral", "quote": quote}}


def evs(items, ticker="T"):
    return build_events(items)[ticker]


def test_syndicated_copy_joins_the_same_event():
    e = evs([item("a", "2026-11-02T09:00:00+05:30", value=120, etype="results"),
             item("b", "2026-11-03T09:00:00+05:30", value=120, etype="results")])
    assert len(e) == 1 and e[0]["article_ids"] == ["a", "b"] and e[0]["date"] == "2026-11-02"


def test_correction_replaces_value_and_keeps_one_event():
    e = evs([item("a", "2026-11-03", value=12000), item("b", "2026-11-03", value=12000),
             item("c", "2026-11-05", value=21000, cue="correction")])
    assert len(e) == 1 and e[0]["value"] == 21000 and e[0]["article_ids"] == ["a", "b", "c"] and e[0]["date"] == "2026-11-03"


def test_arrival_order_does_not_matter():
    shuffled = [item("c", "2026-11-05", value=21000, cue="correction"), item("a", "2026-11-03", value=12000)]
    assert evs(shuffled)[0]["value"] == 21000


def test_rumour_then_denial_is_one_denied_event():
    e = evs([item("a", "2026-11-04", etype="acquisition", cue="rumour"), item("b", "2026-11-05", etype="acquisition", cue="denial")])
    assert len(e) == 1 and e[0]["status"] == "denied" and e[0]["article_ids"] == ["a", "b"]


def test_correction_targets_the_old_story_and_a_late_copy_keeps_its_value():
    scooter_recall = "Bright Mobility recalled 12,000 scooters for a battery fault."
    results = evs([
        item("first", "2026-11-03", value=12000, quote=scooter_recall),
        item("second", "2026-11-04", value=12000, quote="Bright Mobility recalled 12,000 trucks for a brake issue."),
        item("correction", "2026-11-05", value=21000, cue="correction",
             quote="Correction: Bright Mobility's scooter battery recall covers 21,000 scooters, not 12,000."),
        item("copy", "2026-11-06", value=12000, quote=scooter_recall),
    ])
    assert [(event["value"], event["article_ids"]) for event in results] == [
        (21000, ["first", "correction", "copy"]),
        (12000, ["second"]),
    ]


def test_rumour_later_confirmed():
    e = evs([item("a", "2026-11-04", etype="acquisition", cue="rumour"),
             item("b", "2026-11-09", etype="acquisition", value=500, cue="report")])
    assert len(e) == 1 and e[0]["status"] == "confirmed" and e[0]["value"] == 500


def test_denial_without_a_known_rumour_still_appears():
    assert evs([item("a", "2026-11-05", etype="acquisition", cue="denial")])[0]["status"] == "denied"


def test_repeated_rumour_is_one_event():
    e = evs([item("a", "2026-11-04", etype="acquisition", cue="rumour"), item("b", "2026-11-04", etype="acquisition", cue="rumour")])
    assert len(e) == 1


def test_same_type_different_figures_are_different_events():
    e = evs([item("a", "2026-11-02", etype="results", value=120), item("b", "2026-11-15", etype="results", value=None)])
    assert len(e) == 2


def test_same_figure_a_quarter_apart_is_a_new_event():
    e = evs([item("a", "2026-08-01", etype="results", value=120), item("b", "2026-11-02", etype="results", value=120)])
    assert len(e) == 2


def test_two_different_recalls_are_not_merged_when_figures_differ():
    e = evs([item("a", "2026-11-03", value=12000), item("b", "2026-11-20", value=500)])
    assert len(e) == 2


def test_correction_with_no_target_becomes_its_own_event():
    e = evs([item("a", "2026-11-05", value=21000, cue="correction")])
    assert len(e) == 1 and e[0]["status"] == "confirmed" and e[0]["value"] == 21000


def test_companies_are_kept_apart():
    out = build_events([item("a", "2026-11-03", ticker="X", value=1), item("b", "2026-11-03", ticker="Y", value=1)])
    assert set(out) == {"X", "Y"}


def test_date_is_taken_as_written_not_converted_to_utc():
    assert day_of("2026-11-03T01:00:00+05:30").isoformat() == "2026-11-03"


def test_findings_without_an_event_type_make_no_event():
    assert build_events([item("a", "2026-11-03", etype=None)]) == {}
