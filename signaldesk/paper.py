"""One-share paper orders filled from timestamped, regular-session quotes."""
from datetime import timedelta
from decimal import Decimal, InvalidOperation
import re
import sqlite3

from .config import normalize_symbol
from .fundamentals import parse_stamp
from .market import calendar, iso, local_date
from .providers import MassiveProvider, SourceError

START_CASH = Decimal("10000")


def initialize(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS paper_orders (
            id TEXT PRIMARY KEY, symbol TEXT NOT NULL, side TEXT NOT NULL,
            submitted TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Queued',
            quote_ns INTEGER, price TEXT, reason TEXT
        )
    """)


def queue(store, identifier, ticker, side, now):
    if not re.fullmatch(r"[0-9a-zA-Z-]{1,64}", identifier) or side not in {"buy", "sell"}:
        raise ValueError("Provide a valid paper order ID and side.")
    ticker = normalize_symbol(ticker)
    with store.connection() as db:
        initialize(db)
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute("SELECT symbol,side FROM paper_orders WHERE id=?", (identifier,)).fetchone()
        if prior:
            if tuple(prior) != (ticker, side):
                raise ValueError("The order ID is already in use.")
            return
        db.execute("INSERT INTO paper_orders(id,symbol,side,submitted) VALUES(?,?,?,?)",
                   (identifier, ticker, side, iso(now)))


def ledger(rows):
    cash, positions = START_CASH, {}
    for row in rows:
        if row["status"] != "Filled":
            continue
        quantity = 1 if row["side"] == "buy" else -1
        cash -= Decimal(row["price"]) * quantity
        positions[row["symbol"]] = positions.get(row["symbol"], 0) + quantity
    return cash, {symbol: count for symbol, count in positions.items() if count}


def view(store):
    with store.connection() as db:
        try:
            orders = [dict(row) for row in db.execute("SELECT * FROM paper_orders ORDER BY rowid DESC")]
        except sqlite3.OperationalError as error:
            if "no such table: paper_orders" not in str(error):
                raise
            orders = []
    cash, positions = ledger(orders)
    # Serialize timestamps as strings to preserve nanosecond precision in JavaScript.
    for order in orders:
        if order["quote_ns"] is not None:
            order["quote_ns"] = str(order["quote_ns"])
    return {"cash": str(cash), "positions": positions, "orders": orders[:100]}


def next_quote(provider, order, now):
    submitted = parse_stamp(order["submitted"])
    market = calendar()
    for session in market.sessions_in_range(local_date(submitted), local_date(now)):
        opening, closing = market.session_open(session), market.session_close(session)
        start = max(int(submitted.timestamp()) * 10**9 + 10**9, opening.value)
        end = min(int(now.timestamp()) * 10**9 + 1, closing.value)
        if start >= end:
            continue
        response = provider.get(f"/v3/quotes/{order['symbol']}", "Massive stock quotes",
                                **{"timestamp.gte": start, "timestamp.lt": end},
                                sort="timestamp", order="asc", limit=100)
        # Reject malformed, crossed, or zero-size quotes.
        for quote in response.get("results") or []:
            stamp = quote.get("sip_timestamp")
            if type(stamp) is not int or not start <= stamp < end:
                continue
            try:
                bid, ask = (Decimal(str(quote[key])) for key in ("bid_price", "ask_price"))
                if not (bid.is_finite() and ask.is_finite() and 0 < bid <= ask
                        and quote["bid_size"] > 0 and quote["ask_size"] > 0):
                    continue
            except (InvalidOperation, KeyError, TypeError):
                continue
            return stamp, ask if order["side"] == "buy" else bid
        if response.get("next_url"):
            raise SourceError("No eligible quote was found in the initial provider response.")
    return None


def settle(store, provider, now):
    # Process every queued order, including records beyond the dashboard display limit.
    with store.connection() as db:
        initialize(db)
        orders = [dict(row) for row in db.execute("SELECT * FROM paper_orders WHERE status='Queued' ORDER BY rowid")]
    for order in orders:
        expired = now - parse_stamp(order["submitted"]) > timedelta(days=7)
        if not expired and provider is None:
            continue
        try:
            match = None if expired else next_quote(provider, order, now)
        except SourceError as error:
            store.log("Warning", str(error), order["symbol"], now)
            continue
        if not expired and match is None:
            continue
        with store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute("SELECT * FROM paper_orders WHERE status='Filled'").fetchall()
            cash, positions = ledger(rows)
            status, reason = "Filled", None
            stamp, price = match if match else (None, None)
            if expired:
                status, reason = "Expired", "No eligible fill recorded within seven days."
            elif order["side"] == "buy" and price > cash:
                status, reason = "Rejected", "Insufficient virtual cash."
            elif order["side"] == "sell" and not positions.get(order["symbol"]):
                status, reason = "Rejected", "No virtual share is available to sell."
            db.execute("""UPDATE paper_orders SET status=?,quote_ns=?,price=?,reason=?
                          WHERE id=? AND status='Queued'""",
                       (status, stamp if status == "Filled" else None,
                        str(price) if status == "Filled" else None, reason, order["id"]))


def refresh(store, settings, now):
    settle(store, MassiveProvider(settings.massive_key) if settings.massive_key else None, now)
