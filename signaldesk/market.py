from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from math import isfinite
from zoneinfo import ZoneInfo

import exchange_calendars as xcals

ET = ZoneInfo("America/New_York")
UTC = timezone.utc


def now_utc():
    return datetime.now(UTC)


def iso(moment):
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def local_date(moment):
    return moment.astimezone(ET).date()


@lru_cache(maxsize=1)
def calendar():
    return xcals.get_calendar("XNYS", start="2010-01-01", end="2040-12-31")


def latest_complete_session(moment, lag_minutes=120):
    market = calendar()
    session = market.date_to_session(local_date(moment).isoformat(), direction="previous")
    if moment < market.session_close(session) + timedelta(minutes=lag_minutes):
        session = market.previous_session(session)
    return session.date().isoformat()


def trading_sessions(start, end):
    return [session.date().isoformat() for session in calendar().sessions_in_range(start, end)]


@dataclass(frozen=True, slots=True)
class Bar:
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: float

    def __post_init__(self):
        if date.fromisoformat(self.date).isoformat() != self.date:
            raise ValueError("Invalid bar date.")
        prices = (self.open, self.high, self.low, self.close)
        if not all(isfinite(price) and price > 0 for price in prices):
            raise ValueError("Bar prices must be finite and positive.")
        if not self.low <= min(self.open, self.close) <= max(self.open, self.close) <= self.high:
            raise ValueError("Bar violates OHLC ordering.")
        if not isfinite(self.volume) or self.volume < 0:
            raise ValueError("Invalid bar volume.")

    def row(self):
        return [self.date, self.open, self.high, self.low, self.close, self.volume]


def completed_bars(bars, latest_session):
    ordered = {bar.date: bar for bar in bars if bar.date <= latest_session}
    if not ordered:
        return []
    sessions = trading_sessions(min(ordered), max(ordered))
    return [ordered[session] for session in sessions if session in ordered]
