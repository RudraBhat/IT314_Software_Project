"""The sliding-window rate limiter: limit boundary, window expiry, retry hint and isolation."""

from types import SimpleNamespace

import pytest

from app import ratelimit
from app.errors import ApiError

WINDOW = 60


class Clock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def monotonic(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(ratelimit, "time", clock)
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    ratelimit.reset()
    yield clock
    ratelimit.reset()


def _limiter(name: str = "login", limit: int = 3, window: int = WINDOW):
    return ratelimit.rate_limit(name, limit, window).dependency


def _request(ip: str | None = "203.0.113.7"):
    return SimpleNamespace(client=SimpleNamespace(host=ip) if ip else None)


def _refused(check, request) -> ApiError:
    with pytest.raises(ApiError) as caught:
        check(request)
    return caught.value


def test_exactly_the_limit_is_allowed_and_the_next_call_is_refused(clock):
    check = _limiter(limit=3)
    for _ in range(3):
        check(_request())

    error = _refused(check, _request())

    assert error.status == 429
    assert error.code == "RATE_LIMITED"
    assert error.details == {"retry_after_seconds": WINDOW}


def test_retry_hint_counts_down_from_the_oldest_call(clock):
    check = _limiter(limit=2)
    check(_request())
    clock.now += 25
    check(_request())
    clock.now += 5

    assert _refused(check, _request()).details == {"retry_after_seconds": WINDOW - 30}


def test_retry_hint_is_never_below_one_second(clock):
    check = _limiter(limit=1)
    check(_request())
    clock.now += WINDOW - 0.2

    assert _refused(check, _request()).details == {"retry_after_seconds": 1}


def test_a_call_still_counts_at_the_end_of_its_window(clock):
    check = _limiter(limit=1)
    check(_request())
    clock.now += WINDOW

    _refused(check, _request())


def test_calls_older_than_the_window_are_forgotten(clock):
    check = _limiter(limit=2)
    check(_request())
    clock.now += 30
    check(_request())
    clock.now += 31  # the first call has left the window, the second has not

    check(_request())

    _refused(check, _request())


def test_refused_calls_do_not_extend_the_block(clock):
    check = _limiter(limit=1)
    check(_request())
    for _ in range(5):
        clock.now += 10
        _refused(check, _request())
    clock.now += 11

    check(_request())


def test_each_client_address_has_its_own_budget(clock):
    check = _limiter(limit=1)
    check(_request("203.0.113.7"))

    check(_request("203.0.113.8"))

    _refused(check, _request("203.0.113.7"))


def test_each_limit_name_has_its_own_budget(clock):
    login, signup = _limiter("login", limit=1), _limiter("signup", limit=1)
    login(_request())

    signup(_request())

    _refused(login, _request())


def test_requests_without_a_client_address_share_one_budget(clock):
    check = _limiter(limit=1)
    check(_request(None))

    _refused(check, _request(None))
    check(_request())  # a known address is not affected


@pytest.mark.parametrize("value", ["false", "0", "no", "off", " FALSE "])
def test_limiting_can_be_switched_off(clock, monkeypatch, value):
    monkeypatch.setenv("RATE_LIMIT_ENABLED", value)
    check = _limiter(limit=1)

    for _ in range(5):
        check(_request())


def test_limiting_is_on_when_not_configured(clock, monkeypatch):
    monkeypatch.delenv("RATE_LIMIT_ENABLED")
    check = _limiter(limit=1)
    check(_request())

    _refused(check, _request())


def test_reset_clears_every_budget(clock):
    check = _limiter(limit=1)
    check(_request())

    ratelimit.reset()

    check(_request())
