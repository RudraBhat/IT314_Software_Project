"""Password, one-time code and link token primitives in app.security."""

from datetime import datetime
from types import SimpleNamespace

import pyotp
import pytest

from app import security

# A fixed Unix time in the middle of a 30 second TOTP step.
NOW = 1_780_315_215
SECRET = "JBSWY3DPEHPK3PXP"


@pytest.fixture
def frozen_totp_clock(monkeypatch):
    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromtimestamp(NOW, tz)

    # Only the library's view of the clock changes, not the datetime module itself.
    monkeypatch.setattr("pyotp.totp.datetime", SimpleNamespace(datetime=Frozen))


def _code(steps: int) -> str:
    return pyotp.TOTP(SECRET).at(NOW, counter_offset=steps)


def test_password_verifies_only_against_its_own_hash():
    stored = security.hash_password("Correct-Horse-9!")

    assert security.verify_password(stored, "Correct-Horse-9!") is True
    assert security.verify_password(stored, "correct-horse-9!") is False


def test_an_account_without_a_password_never_verifies(monkeypatch):
    # Even a password that matches the stand-in hash used for timing must be refused.
    monkeypatch.setattr(security, "_DUMMY_HASH", security.hash_password("stand-in-password"))

    assert security.verify_password(None, "stand-in-password") is False


def test_a_malformed_stored_hash_is_a_failed_login():
    assert security.verify_password("not-a-hash", "anything") is False


@pytest.mark.parametrize("steps", [-1, 0, 1])
def test_one_time_code_allows_one_step_of_clock_drift(frozen_totp_clock, steps):
    assert security.verify_totp(SECRET, _code(steps)) is True


@pytest.mark.parametrize("steps", [-2, 2])
def test_one_time_code_outside_the_drift_window_is_refused(frozen_totp_clock, steps):
    assert security.verify_totp(SECRET, _code(steps)) is False


def test_one_time_code_may_be_typed_with_spaces(frozen_totp_clock):
    code = _code(0)

    assert security.verify_totp(SECRET, f" {code[:3]} {code[3:]} ") is True


@pytest.mark.parametrize("code", ["", "12345", "1234567", "12345a", "-12345"])
def test_one_time_code_must_be_six_digits(frozen_totp_clock, code):
    assert security.verify_totp(SECRET, code) is False


def test_provisioning_uri_names_the_account_and_the_service():
    uri = security.provisioning_uri(SECRET, "officer@example.in")

    parsed = pyotp.parse_uri(uri)
    assert parsed.secret == SECRET
    assert parsed.name == "officer@example.in"
    assert parsed.issuer == "ResQ"


def test_link_tokens_are_long_and_unique():
    tokens = {security.generate_secure_token() for _ in range(20)}

    assert len(tokens) == 20
    # 32 random bytes are 43 URL-safe characters.
    assert {len(token) for token in tokens} == {43}


def test_link_tokens_are_stored_as_a_hash_that_ignores_surrounding_space():
    digest = security.hash_token("reset-token")

    assert digest == security.hash_token("  reset-token\n")
    assert len(digest) == 64
    assert "reset-token" not in digest
