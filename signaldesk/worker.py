"""Bounded, restartable market checks shared by local and GitHub schedulers."""
from bisect import bisect_right
from contextlib import contextmanager
from datetime import timedelta
import fcntl
import logging
from urllib.parse import urlsplit

from . import paper
from .assessment import VERSION, assess, feature_vector, model_probability
from .config import ARCHIVE_NAMES
from .fundamentals import parse_stamp, research
from .market import Bar, iso, latest_complete_session, local_date, now_utc, trading_sessions
from .providers import (ARCHIVE_ID, ArchiveProvider, Http, SourceError, provider_for)
from .signals import make_signal, outcome
from .technical import detect_pattern, indicators

LOG = logging.getLogger(__name__)
BENCHMARKS = ("SPY", "QQQ")
REPLAY_SESSIONS = 170
CHART_SESSIONS = 520


@contextmanager
def acquire_run(database):
    with database.with_suffix(database.suffix + ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def due_at(entry, github=False):
    if not entry["last_attempt"]:
        return None
    attempt = parse_stamp(entry["last_attempt"])
    if github:
        # Bucket delayed runs into the UTC hourly window anchored at :17.
        # Checking against wall-clock attempt time alone skips whole windows after a delay.
        attempt = (attempt - timedelta(minutes=17)).replace(minute=17, second=0, microsecond=0)
    return attempt + timedelta(minutes=entry["interval_minutes"])


def selected_entries(entries, now, force, symbol=None, github=False):
    return [
        entry for entry in entries
        if entry["enabled"] and (symbol is None or symbol == entry["symbol"])
        and (force or due_at(entry, github) is None or due_at(entry, github) <= now)
    ]


def benchmark_data(provider, store, expected, now):
    results = {}
    for symbol in BENCHMARKS:
        key = f"benchmark:{type(provider).__name__}:{symbol}"
        cached = store.cached(key)
        if (cached and cached[1]["session"] == expected
                and (now - parse_stamp(cached[0])) < timedelta(minutes=180)):
            bars = [Bar(*bar) for bar in cached[1]["bars"]]
        else:
            try:
                bars = provider.bars(symbol, expected).bars
                store.set_cache(key, iso(now), {"session": expected, "bars": [bar.row() for bar in bars]})
            except SourceError as error:
                LOG.info("%s benchmark unavailable: %s", symbol, error)
                continue
        results[symbol] = ([bar.date for bar in bars], bars)
    return results


def market_at(benchmarks, session):
    result = []
    for symbol, (dates, bars) in benchmarks.items():
        i = bisect_right(dates, session) - 1
        if i < 20 or dates[i] != session:
            continue
        result.append({"symbol": symbol, "session": dates[i], "close": bars[i].close,
                       "return_20": round(bars[i].close / bars[i - 20].close - 1, 6)})
    return result


def replay_series(store, symbol, series, rows, vectors, benchmarks, observed):
    bars = series.bars
    stamp = f"{VERSION}:{bars[-1].date}"
    key = f"replay:{series.source_id}:{symbol}"
    cached = store.cached(key)
    if cached and cached[1] == stamp:
        return 0
    records = []
    for i in range(max(50, len(bars) - REPLAY_SESSIONS), len(bars)):
        pattern = detect_pattern(bars[i], rows[i], rows[i - 1])
        if pattern is None:
            continue
        context = {"market": market_at(benchmarks, bars[i].date)}
        prob, samples = model_probability(bars, rows, i, vectors)
        evaluation = assess(rows[i], prob, samples, context, replay=True)
        records.append(make_signal(symbol, series.source_id, pattern, rows[i], evaluation,
                                   context, "Replay", observed))
    count = store.save_signals(records)
    store.set_cache(key, iso(observed), stamp)
    return count


def coverage_complete(bars):
    if len(bars) < 20:
        return False
    latest = bars[-20:]
    expected = trading_sessions(latest[0].date, latest[-1].date)
    return expected == [bar.date for bar in latest]


def price_view(series, rows, expected, offline, issue):
    bars = series.bars
    prior = bars[-2].close if len(bars) > 1 else None
    mode = "Archive" if series.source_id == ARCHIVE_ID else (
        "Stale" if issue or bars[-1].date != expected else "Current EOD")
    return {
        "source": series.source, "source_url": series.source_url, "source_id": series.source_id,
        "adjustment": series.adjustment, "date": bars[-1].date, "expected": expected,
        "close": bars[-1].close, "change": bars[-1].close - prior if prior else None,
        "change_pct": bars[-1].close / prior - 1 if prior else None,
        "mode": mode, "issue": issue, "complete_recent": coverage_complete(bars),
        "bars": [bar.row() for bar in bars[-CHART_SESSIONS:]],
        "lines": {key: [round(row[key], 5) if row[key] is not None else None
                        for row in rows[-CHART_SESSIONS:]] for key in ("ema9", "ema20", "sma50", "sma200")},
        "offline": offline,
    }


def analyze_symbol(store, settings, entry, provider, benchmarks, expected, started, offline, clock):
    symbol = entry["symbol"]
    previous = store.asset(symbol) or {}
    context = {} if offline else research(settings, store, symbol, started, provider)
    view = {"symbol": symbol, "name": ARCHIVE_NAMES.get(symbol) or context.get("company") or previous.get("name") or symbol,
            "checked_at": iso(started), "research": context, "prices": None,
            "indicators": None, "assessment": None, "candidate": None}
    try:
        series = provider.bars(symbol, expected)
    except SourceError as error:
        prices = previous.get("prices")
        # Retain the last known view and keep the current research independently dated.
        if prices:
            view.update({key: previous[key] for key in ("prices", "indicators", "assessment")})
            view["prices"] = dict(prices, issue=str(error), mode="Archive" if prices["source_id"] == ARCHIVE_ID else "Stale")
        view["price_error"] = str(error)
        store.save_asset(symbol, view, clock(), success=False)
        store.log("Warning", str(error), symbol, clock())
        return False

    if not series.bars:
        view["price_error"] = "No completed sessions are available."
        store.save_asset(symbol, view, clock(), success=False)
        store.log("Warning", view["price_error"], symbol, clock())
        return False

    bars = series.bars
    rows = indicators(bars)
    vectors = [feature_vector(row) for row in rows]
    is_archive = series.source_id == ARCHIVE_ID
    session = bars[-1].date
    technical_context = {"market": market_at(benchmarks, session)}
    analysis_context = technical_context if is_archive else {**context, **technical_context}
    probability, samples = model_probability(bars, rows, len(bars) - 1, vectors)
    assessment = assess(rows[-1], probability, samples, analysis_context, replay=is_archive)
    prices = price_view(series, rows, expected, offline, None)
    view.update(prices=prices, indicators=rows[-1], assessment=assessment, market=technical_context["market"])
    observed = clock()
    replay_count = replay_series(store, symbol, series, rows, vectors, benchmarks, observed)
    if replay_count:
        store.log("Info", f"Recorded {replay_count} historical replay patterns.", symbol, observed)
    pattern = detect_pattern(bars[-1], rows[-1], rows[-2] if len(rows) > 1 else None)
    fresh = (not is_archive and prices["mode"] == "Current EOD" and prices["complete_recent"]
             and session == latest_complete_session(observed, settings.eod_lag))
    if pattern and (fresh or is_archive):
        origin = "Replay" if is_archive else "Forward"
        record = make_signal(symbol, series.source_id, pattern, rows[-1], assessment, analysis_context, origin, observed)
        if fresh:
            created = store.save_signals([record], webhook_enabled=bool(settings.webhook_url))
            if created:
                label = "Confirmed" if record["confirmed"] else "Unconfirmed"
                store.log("Signal" if record["confirmed"] else "Info",
                          f"{label} paper pattern recorded for {session}.", symbol, observed)
        view["candidate"] = store.signal(record["id"]) if fresh else record

    resolved = 0
    for record in store.pending(symbol, series.source_id):
        result = outcome(record, bars)
        if result:
            resolved += store.confirm_outcome(record["id"], result)
    if resolved:
        store.log("Info", f"Evaluated {resolved} paper outcomes.", symbol, observed)
    failed = not is_archive and not fresh
    if failed:
        view["price_error"] = "Expected session or recent price coverage is incomplete. Forward signals are paused."
        view["prices"] = dict(prices, mode="Stale", issue=view["price_error"])
    for name, status in context.get("sources", {}).items():
        if status["state"] in {"unavailable", "cached"}:
            store.log("Warning", f"{name}. {status['message']}", symbol, observed)
    store.save_asset(symbol, view, observed, success=not failed)
    store.log("Warning" if failed else "Success", view.get("price_error") or
              (f"Reviewed archived prices through {session}." if is_archive else f"Analyzed the {session} daily close."),
              symbol, observed)
    return not failed


def deliver_alerts(store, settings, now, http=None):
    if not settings.webhook_url:
        return
    try:
        target = urlsplit(settings.webhook_url)
    except ValueError:
        target = None
    if not target or target.scheme != "https" or not target.hostname or target.username:
        store.log("Warning", "Alert delivery requires a valid HTTPS endpoint.", moment=now)
        return
    http = http or Http()
    for alert in store.due_alerts(now):
        headers = {"Content-Type": "application/json", "Idempotency-Key": alert["id"]}
        if settings.webhook_token:
            headers["Authorization"] = f"Bearer {settings.webhook_token}"
        try:
            http.read(settings.webhook_url, "Signal webhook", headers=headers,
                      payload=alert["payload"], attempts=1)
        except SourceError as error:
            store.alert_result(alert, now, False)
            store.log("Warning", str(error), alert["payload"]["symbol"], now)
        else:
            store.alert_result(alert, now, True)
            store.log("Success", "Paper signal notification delivered.", alert["payload"]["symbol"], now)


def run_analysis(store, settings, force=False, offline=False, symbol=None, clock=now_utc, provider=None):
    with acquire_run(store.path) as acquired:
        if not acquired:
            return {"busy": True, "processed": 0, "errors": 0, "due": 0}
        started = clock()
        entries = selected_entries(store.watchlist(), started, force, symbol, settings.scheduler == "github")
        run_id = store.start_run(started, len(entries))
        errors = processed = 0
        try:
            if entries:
                selected_provider = provider or (ArchiveProvider() if offline else provider_for(settings))
                expected = latest_complete_session(started, settings.eod_lag)
                benchmarks = benchmark_data(selected_provider, store, expected, started)
                for entry in entries:
                    ticker = entry["symbol"]
                    if not store.attempt(ticker, clock()):
                        continue
                    try:
                        success = analyze_symbol(store, settings, entry, selected_provider,
                                                 benchmarks, expected, started, offline, clock)
                    except (SourceError, ValueError, TypeError, KeyError, OSError) as error:
                        # Persist a safe failure and preserve already committed assets.
                        LOG.warning("Analysis failed for %s (%s)", ticker, type(error).__name__)
                        store.log("Error", "Analysis could not validate or persist source data.", ticker, clock())
                        success = False
                    processed += int(success)
                    errors += int(not success)
            if not offline:
                paper.refresh(store, settings, clock())
                deliver_alerts(store, settings, clock())
        except Exception as error:
            errors += 1
            LOG.error("The analysis run encountered %s", type(error).__name__)
            store.log("Error", "Analysis stopped before all checks could run.", moment=clock())
            raise
        finally:
            store.finish_run(run_id, clock(), processed, errors, bool(entries))
        return {"busy": False, "processed": processed, "errors": errors, "due": len(entries)}


def dashboard_snapshot(store, settings, clock=now_utc):
    now = clock()
    snapshot = store.snapshot()
    snapshot["paper"] = {**paper.view(store), "feed_configured": bool(settings.massive_key)}
    checks = [due_at(entry, settings.scheduler == "github") or now
              for entry in snapshot["watchlist"] if entry["enabled"]]
    latest = latest_complete_session(now, settings.eod_lag)
    for asset in snapshot["assets"].values():
        prices = asset.get("prices")
        if prices and prices["mode"] == "Current EOD" and prices["date"] != latest:
            prices.update(mode="Stale", expected=latest, issue="Waiting for the expected completed session.")
            asset["candidate"] = None
    primary = "Massive" if settings.massive_key else "CC0 archive"
    snapshot["system"] = {
        "generated_at": iso(now), "scheduler": settings.scheduler, "provider": primary,
        "next_due": iso(min(checks)) if checks else None, "expected_session": latest,
        "webhook": bool(settings.webhook_url), "version": VERSION,
        "research_date": local_date(now).isoformat(),
    }
    return snapshot
