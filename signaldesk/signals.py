"""Research signal creation and next-session outcome evaluation."""
from bisect import bisect_left
from datetime import date, timedelta
import hashlib

from .assessment import HORIZON, MINIMUM_MOVE, classify_pattern
from .market import calendar, iso, local_date, trading_sessions


def make_signal(symbol, source_id, pattern, row, assessment, context, origin, observed):
    name, direction, level = pattern
    confirmed, reasons = classify_pattern(pattern, assessment, row, context)
    input_key = "|".join((symbol, source_id, origin, row["date"]))
    identifier = hashlib.sha256(input_key.encode()).hexdigest()[:24]
    return {
        "id": identifier, "symbol": symbol, "source_id": source_id, "origin": origin,
        "session": row["date"], "observed_at": iso(observed), "pattern": name,
        "direction": "Upside" if direction > 0 else "Downside", "confirmed": confirmed,
        "price": round(row["close"], 4), "level": round(level, 4),
        "reasoning": reasons, "assessment": assessment,
        "horizon": HORIZON, "minimum_move": MINIMUM_MOVE,
        "entry_after": first_entry(row["date"], observed, origin),
    }


def first_entry(session, observed, origin):
    market = calendar()
    next_session = market.next_session(session)
    if origin == "Replay":
        return next_session.date().isoformat()
    candidate = market.date_to_session(local_date(observed).isoformat(), direction="next")
    if candidate < next_session:
        candidate = next_session
    if market.session_open(candidate) <= observed:
        candidate = market.next_session(candidate)
    return candidate.date().isoformat()


def outcome(record, bars):
    entry = date.fromisoformat(record["entry_after"])
    horizon = record["horizon"]
    # The maximum span covers holiday-shortened weeks for the five-session outcome.
    sessions = trading_sessions(entry.isoformat(), (entry + timedelta(days=30)).isoformat())[:horizon]
    if len(sessions) < horizon or not bars or bars[-1].date < sessions[-1]:
        return None

    dates = [item.date for item in bars]
    start = bisect_left(dates, sessions[0])
    window = bars[start:start + horizon]
    if [bar.date for bar in window] != sessions:
        return {"result": "Insufficient price coverage", "entry_date": sessions[0],
                "end_date": sessions[-1], "return": None, "directed_return": None}
    move = window[-1].close / window[0].open - 1
    directed_move = move if record["direction"] == "Upside" else -move
    minimum = record["minimum_move"]
    return {
        "result": "Hit" if directed_move >= minimum else "Miss" if directed_move <= -minimum else "Flat",
        "entry_date": window[0].date, "end_date": window[-1].date,
        "entry": window[0].open, "exit": window[-1].close,
        "return": round(move, 6), "directed_return": round(directed_move, 6),
    }
