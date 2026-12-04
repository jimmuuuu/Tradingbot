from datetime import datetime, timezone

import pytest

from signaldesk.assessment import assess, classify_pattern, model_probability
from signaldesk.market import Bar, completed_bars, latest_complete_session, trading_sessions
from signaldesk.providers import ArchiveProvider, MassiveProvider, SourceError
from signaldesk.signals import first_entry, outcome
from signaldesk.technical import detect_pattern, indicators, moving_average, smoothed, structure_at

UTC = timezone.utc


def at(stamp):
    return datetime.fromisoformat(stamp).replace(tzinfo=UTC)


def test_market_close_weekends_holidays_and_early_close():
    assert latest_complete_session(at("2026-12-04T19:00:00")) == "2026-12-03"
    assert latest_complete_session(at("2026-12-04T23:01:00")) == "2026-12-04"
    assert latest_complete_session(at("2026-12-06T21:00:00")) == "2026-12-04"
    assert latest_complete_session(at("2026-11-26T23:05:00")) == "2026-11-25"
    assert latest_complete_session(at("2026-11-27T20:01:00")) == "2026-11-27"


def test_invalid_bars_raise_and_weekends_are_removed():
    with pytest.raises(ValueError, match="OHLC"):
        Bar("2026-12-03", 10, 9, 8, 11, 1000)
    with pytest.raises(ValueError, match="finite"):
        Bar("2026-12-03", 10, float("inf"), 8, 11, 1000)
    regular = Bar("2026-12-03", 10, 11, 9, 10, 1000)
    updated = Bar("2026-12-03", 10, 11, 9, 11, 1000)
    weekend = Bar("2026-12-05", 10, 11, 9, 10, 1000)
    assert completed_bars([weekend, regular, updated], "2026-12-05") == [updated]


def test_average_seed_and_wilder_rsi_macd_atr():
    assert smoothed([1, 2, 3, 4, 5], 3) == [None, None, 2, 3, 4]
    assert moving_average([1, 2, 3, 8], 3) == [None, None, 2, 13 / 3]
    days = trading_sessions("2024-01-02", "2024-04-01")
    bars = [Bar(day, 100 + i, 102 + i, 99 + i, 101 + i, 1000)
            for i, day in enumerate(days)]
    rows = indicators(bars)
    assert rows[7]["ema9"] is None
    assert rows[8]["ema9"] == 105
    assert rows[19]["ema20"] == 110.5
    assert rows[48]["sma50"] is None
    assert rows[49]["sma50"] == 125.5
    assert rows[-1]["atr"] == pytest.approx(3)
    assert rows[-1]["macd"] == pytest.approx(7)
    assert rows[-1]["macd_hist"] == pytest.approx(0)
    assert rows[-1]["rsi"] == 100
    assert rows[-1]["relative_volume"] == 1


@pytest.fixture(scope="module")
def archive():
    bars = ArchiveProvider().bars("TTWO", "2017-11-10").bars
    return bars, indicators(bars)


def test_ttwo_archive_indicators(archive):
    bars, rows = archive
    assert len(bars) == 930
    assert bars[-1].date == "2017-11-10"
    assert bars[-1].close == 115.68
    assert rows[-1]["sma200"] == pytest.approx(78.42725)
    assert rows[-1]["support"] == 102.1
    assert rows[-1]["resistance"] == 120.62
    assert rows[-1]["structure"] == "Higher highs & higher lows"
    assert rows[-1]["volatility"] == pytest.approx(39.610117)


def test_no_future_bars_used_for_patterns_or_training(archive):
    bars, rows = archive
    index = 650
    assert rows[index] == indicators(bars[:index + 1])[-1]
    assert rows[index]["structure"] == structure_at(bars[:index + 1], index)
    prob, samples = model_probability(bars, rows, index)
    assert .0 < prob < 1
    assert samples >= 85
    assert (prob, samples) == model_probability(bars[:index + 1], rows[:index + 1], index)
    assert model_probability(bars, rows, 100) == (None, 0)


def test_confirmation_combines_agreement_volume_and_event_risk(archive):
    bars, rows = archive
    index = next(i for i, bar in enumerate(bars) if bar.date == "2017-11-08")
    row = rows[index]
    pattern = detect_pattern(bars[index], row, rows[index - 1])
    assert pattern == ("Range breakout", 1, row["resistance"])
    evaluation = assess(row, .7, 220)
    assert evaluation["bias"] == "Bullish"
    assert evaluation["supporting"] and evaluation["conflicting"] and evaluation["risks"]
    assert classify_pattern(pattern, evaluation, row, {})[0]
    assert not classify_pattern(pattern, evaluation, dict(row, relative_volume=.4), {})[0]
    assert not classify_pattern(pattern, evaluation, row, {"event_risk": True})[0]


def test_insufficient_history_is_explicit(archive):
    _, rows = archive
    analysis = assess(rows[8], None, 0)
    assert analysis["bias"] == "Neutral"
    assert analysis["uncertainty"] == "High"
    assert "200" in " ".join(analysis["risks"])


def test_paper_entry_respects_delayed_observation():
    assert first_entry("2026-12-03", at("2026-12-04T14:29:00"), "Forward") == "2026-12-04"
    assert first_entry("2026-12-03", at("2026-12-04T14:31:00"), "Forward") == "2026-12-07"
    assert first_entry("2026-12-03", at("2026-12-15T14:31:00"), "Replay") == "2026-12-04"


def test_outcomes_use_next_open_fifth_close_and_never_fill_missing_days():
    days = trading_sessions("2026-11-23", "2026-12-03")
    bars = [Bar(day, 100, 107, 99, 100 + i, 1000) for i, day in enumerate(days)]
    record = {"entry_after": "2026-11-24", "horizon": 5, "minimum_move": .01, "direction": "Upside"}
    assert outcome(record, bars[:4]) is None
    result = outcome(record, bars)
    assert (result["entry_date"], result["end_date"], result["return"]) == ("2026-11-24", "2026-12-01", .05)
    assert result["result"] == "Hit"
    assert outcome(dict(record, direction="Downside"), bars)["result"] == "Miss"
    assert outcome(dict(record, minimum_move=.10), bars)["result"] == "Flat"
    assert outcome(record, bars[:3] + bars[4:])["result"] == "Insufficient price coverage"


def test_massive_price_response_normalizes_time_and_rejects_no_data():
    calls = []

    class HttpStub:
        def json(self, url, label, headers):
            calls.append((url, headers))
            return {"status": "OK", "results": [
                {"t": at("2026-12-03T05:00:00").timestamp() * 1000,
                 "o": 30.0, "h": 32.5, "l": 29.0, "c": 32.0, "v": 1200},
                {"t": at("2026-12-04T05:00:00").timestamp() * 1000,
                 "o": 30.0, "h": 32.5, "l": 29.0, "c": 32.0, "v": 1200},
            ]}

    provider = MassiveProvider("test-fixture", HttpStub())
    series = provider.bars("TTWO", "2026-12-03")
    assert [bar.date for bar in series.bars] == ["2026-12-03"]
    assert calls[0][0].startswith("https://api.massive.com/v2/aggs/ticker/TTWO/")
    assert calls[0][1]["Authorization"] == "Bearer test-fixture"
    with pytest.raises(SourceError, match="no completed"):
        provider.bars("TTWO", "2026-12-02")
