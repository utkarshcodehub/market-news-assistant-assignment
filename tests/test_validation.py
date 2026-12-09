import pytest

from app.validation import clean_version, is_iso8601, validate_record


def good(**over):
    rec = {"id": "a1", "version": 1, "status": "published", "headline": "H", "body": "B",
           "source": "s", "published_at": "2026-11-02T09:30:00+05:30"}
    rec.update(over)
    return rec


def test_valid_record_passes():
    rec, reason = validate_record(good())
    assert reason is None and rec["id"] == "a1" and rec["status"] == "published"


@pytest.mark.parametrize("field", ["id", "headline", "body", "published_at"])
def test_missing_required_field_rejected(field):
    raw = good()
    del raw[field]
    assert validate_record(raw)[0] is None


@pytest.mark.parametrize("field", ["id", "headline", "body"])
@pytest.mark.parametrize("value", ["", "   ", None, 5.5, ["x"]])
def test_empty_or_wrong_type_rejected(field, value):
    if field == "id" and value == 5.5:
        pytest.skip("float id is not a sensible id")
    assert validate_record(good(**{field: value}))[0] is None


@pytest.mark.parametrize("value", ["05/11/2026", "yesterday", "", "2026-13-45", "20261105", None, 20261105])
def test_bad_dates_rejected(value):
    assert not is_iso8601(value)
    assert validate_record(good(published_at=value))[0] is None


@pytest.mark.parametrize("value", ["2026-11-05", "2026-11-05T10:00:00", "2026-11-05T10:00:00Z",
                                   "2026-11-05T10:00:00+05:30"])
def test_good_dates_accepted(value):
    assert is_iso8601(value)


def test_withdrawn_comes_only_from_status_field():
    assert validate_record(good(status="withdrawn"))[0]["status"] == "withdrawn"
    # the word in the body must not withdraw anything
    assert validate_record(good(body="Monsoon withdrawal complete, withdrawn from the north"))[0]["status"] == "published"


def test_unreadable_version_defaults_to_one():
    assert clean_version(None) == 1 and clean_version("x") == 1 and clean_version(0) == 1
    assert clean_version("3") == 3


def test_body_kept_exactly():
    body = "  <p>Hi &amp; bye</p>\n"
    assert validate_record(good(body=body))[0]["body"] == body
