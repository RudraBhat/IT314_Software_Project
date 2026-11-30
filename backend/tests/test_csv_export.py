"""CSV downloads: formula neutralising, value formatting and response headers."""

import csv
import io
from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.services import csv_export

EXPORTED_AT = datetime(2026, 3, 4, 5, 6, 7, tzinfo=UTC)


@pytest.fixture
def frozen_clock(monkeypatch):
    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            assert tz is not None, "export timestamps must be taken in UTC, not local time"
            return EXPORTED_AT.astimezone(tz)

    monkeypatch.setattr(csv_export, "datetime", Frozen)


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@", "\t", "\r"])
def test_text_a_spreadsheet_would_run_is_quoted(prefix):
    value = f"{prefix}HYPERLINK(1)"

    assert csv_export.csv_cell(value) == "'" + value


@pytest.mark.parametrize("value", ["Ward 7", "a=b", "x+1", "", " =spaced"])
def test_ordinary_text_is_unchanged(value):
    assert csv_export.csv_cell(value) == value


def test_values_are_formatted_for_people():
    india = timezone(timedelta(hours=5, minutes=30))

    assert csv_export.csv_cell(None) == ""
    assert csv_export.csv_cell(True) == "yes"
    assert csv_export.csv_cell(False) == "no"
    assert csv_export.csv_cell(0) == "0"
    assert csv_export.csv_cell(datetime(2026, 3, 4, 10, 30, tzinfo=india)) == "2026-03-04 05:00 UTC"


def test_response_is_an_uncached_attachment_named_with_the_utc_time(frozen_clock):
    response = csv_export.csv_response(["name"], [["Asha"]], "incidents")

    assert response.headers["content-disposition"] == 'attachment; filename="incidents-20260304-0506.csv"'
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    assert response.headers["access-control-expose-headers"] == "Content-Disposition, X-Export-Truncated"


@pytest.mark.parametrize(("truncated", "header"), [(True, "true"), (False, "false")])
def test_response_says_whether_rows_were_cut(truncated, header):
    response = csv_export.csv_response(["name"], [], "incidents", truncated=truncated)

    assert response.headers["x-export-truncated"] == header


def test_rows_are_complete_unless_stated():
    assert csv_export.csv_response(["name"], [], "incidents").headers["x-export-truncated"] == "false"


def test_body_has_a_byte_order_mark_and_neutralised_rows():
    response = csv_export.csv_response(["name", "note"], [["=cmd", "અમદાવાદ, ward 2"]], "incidents")

    text = response.body.decode("utf-8")
    assert text.startswith("﻿")
    assert list(csv.reader(io.StringIO(text[1:], newline=""))) == [
        ["name", "note"],
        ["'=cmd", "અમદાવાદ, ward 2"],
    ]
