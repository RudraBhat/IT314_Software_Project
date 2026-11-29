"""Signed tokens tolerate a few seconds of clock difference, and no more."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app import security


def _token_issued_at(offset_seconds: int, lifetime_seconds: int = 900) -> str:
    issued = datetime.now(UTC) + timedelta(seconds=offset_seconds)
    claims = {
        "sub": "user", "tv": 0, "purpose": security.ACCESS,
        "iat": issued, "exp": issued + timedelta(seconds=lifetime_seconds),
    }
    return jwt.encode(claims, security._secret(), algorithm="HS256")


@pytest.mark.parametrize("offset", [0, 3])
def test_a_small_clock_difference_does_not_reject_a_new_token(offset):
    assert security.decode_token(_token_issued_at(offset), security.ACCESS) is not None


def test_a_token_from_well_in_the_future_is_refused():
    assert security.decode_token(_token_issued_at(60), security.ACCESS) is None


def test_an_expired_token_is_refused_once_past_the_clock_tolerance():
    assert security.decode_token(_token_issued_at(-120, lifetime_seconds=60), security.ACCESS) is None


def test_a_token_is_only_good_for_its_own_purpose():
    assert security.decode_token(_token_issued_at(0), security.MFA) is None
