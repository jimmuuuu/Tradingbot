"""SQLite watchlist, snapshots, logs, and durable paper-signal lifecycle."""
from contextlib import contextmanager
from datetime import timedelta
import json
from pathlib import Path
import sqlite3

from .config import ARCHIVE_NAMES, MAX_WATCHLIST
from .market import iso, now_utc

SCHEMA = """
CREATE TABLE IF NOT EXISTS watchlist (
    symbol TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    interval_minutes INTEGER NOT NULL,
    last_attempt TEXT,
    last_success TEXT
);
CREATE TABLE IF NOT EXISTS assets (
    symbol TEXT PRIMARY KEY,
    body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS signals (
    id TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    source_id TEXT NOT NULL,
    origin TEXT NOT NULL,
    session TEXT NOT NULL,
    confirmed INTEGER NOT NULL,
    body TEXT NOT NULL,
    outcome TEXT,
    UNIQUE (symbol, source_id, origin, session)
);
CREATE INDEX IF NOT EXISTS signals_lookup ON signals (symbol, source_id, origin, session DESC);
CREATE TABLE IF NOT EXISTS alerts (
    id TEXT PRIMARY KEY REFERENCES signals(id),
    payload TEXT NOT NULL,
    state TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    due TEXT NOT NULL,
    delivered TEXT
);
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY,
    time TEXT NOT NULL,
    level TEXT NOT NULL,
    symbol TEXT,
    message TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cache (
    key TEXT PRIMARY KEY,
    time TEXT NOT NULL,
    body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    start TEXT NOT NULL,
    end TEXT,
    state TEXT NOT NULL,
    due INTEGER NOT NULL DEFAULT 0,
    processed INTEGER NOT NULL DEFAULT 0,
    errors INTEGER NOT NULL DEFAULT 0
);
"""


def pack(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


class Store:
    def __init__(self, path, default_entries=()):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(SCHEMA)
            initialized = db.execute("SELECT 1 FROM cache WHERE key='initialized'").fetchone()
            if not initialized:
                db.executemany("INSERT OR IGNORE INTO watchlist(symbol, enabled, interval_minutes) VALUES(?,?,?)", [
                    (item["symbol"], item["enabled"], item["interval_minutes"]) for item in default_entries])
                db.execute("INSERT OR IGNORE INTO cache VALUES('initialized', ?, 'true')", (iso(now_utc()),))

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=20)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def watchlist(self):
        with self.connection() as db:
            rows = db.execute("SELECT * FROM watchlist ORDER BY rowid").fetchall()
        return [{**dict(row), "enabled": bool(row["enabled"])} for row in rows]

    def write_watchlist(self, entries):
        # Reserve a writer before reading current entries to prevent lost updates.
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            current = {row["symbol"] for row in db.execute("SELECT symbol FROM watchlist")}
            target = {item["symbol"] for item in entries}
            db.executemany("DELETE FROM watchlist WHERE symbol=?", [(symbol,) for symbol in current - target])
            db.executemany("""
                INSERT INTO watchlist(symbol, enabled, interval_minutes) VALUES(?,?,?)
                ON CONFLICT(symbol) DO UPDATE SET
                    last_attempt=CASE WHEN excluded.enabled>watchlist.enabled THEN NULL ELSE last_attempt END,
                    enabled=excluded.enabled, interval_minutes=excluded.interval_minutes
                """, [(item["symbol"], item["enabled"], item["interval_minutes"]) for item in entries])

    def add_stock(self, entry):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT COUNT(*) FROM watchlist").fetchone()[0] >= MAX_WATCHLIST:
                raise ValueError(f"The watchlist supports up to {MAX_WATCHLIST} stocks.")
            try:
                db.execute("INSERT INTO watchlist(symbol, enabled, interval_minutes) VALUES(?,?,?)",
                           (entry["symbol"], entry["enabled"], entry["interval_minutes"]))
            except sqlite3.IntegrityError:
                raise ValueError("This ticker is already on the watchlist.") from None

    def edit_stock(self, entry):
        with self.connection() as db:
            cursor = db.execute("""
                UPDATE watchlist SET
                    last_attempt=CASE WHEN ?>enabled THEN NULL ELSE last_attempt END,
                    enabled=?, interval_minutes=? WHERE symbol=?
                """, (entry["enabled"], entry["enabled"], entry["interval_minutes"], entry["symbol"]))
            return cursor.rowcount == 1

    def remove_stock(self, symbol):
        with self.connection() as db:
            return db.execute("DELETE FROM watchlist WHERE symbol=?", (symbol,)).rowcount == 1

    def attempt(self, symbol, moment):
        with self.connection() as db:
            return db.execute("UPDATE watchlist SET last_attempt=? WHERE symbol=? AND enabled=1",
                              (iso(moment), symbol)).rowcount == 1

    def cached(self, key):
        with self.connection() as db:
            row = db.execute("SELECT time, body FROM cache WHERE key=?", (key,)).fetchone()
        return (row["time"], json.loads(row["body"])) if row else None

    def set_cache(self, key, stamp, value):
        with self.connection() as db:
            db.execute("INSERT OR REPLACE INTO cache VALUES(?,?,?)", (key, stamp, pack(value)))

    def log(self, level, message, symbol=None, moment=None):
        with self.connection() as db:
            db.execute("INSERT INTO activity(time, level, symbol, message) VALUES(?,?,?,?)",
                       (iso(moment or now_utc()), level, symbol, message))
            db.execute("DELETE FROM activity WHERE id <= (SELECT MAX(id) - 3000 FROM activity)")

    def start_run(self, now, due):
        with self.connection() as db:
            db.execute("UPDATE runs SET state='Interrupted', end=? WHERE end IS NULL", (iso(now),))
            return db.execute("INSERT INTO runs(start,state,due) VALUES(?,?,?)",
                              (iso(now), "Running", due)).lastrowid

    def finish_run(self, run_id, moment, processed, errors, available):
        state = "Failed" if errors and not processed else "Degraded" if errors else (
            "Completed" if available else "Up to date")
        with self.connection() as db:
            db.execute("UPDATE runs SET end=?, processed=?, errors=?, state=? WHERE id=?",
                       (iso(moment), processed, errors, state, run_id))

    def asset(self, symbol):
        with self.connection() as db:
            row = db.execute("SELECT body FROM assets WHERE symbol=?", (symbol,)).fetchone()
        return json.loads(row["body"]) if row else None

    def save_asset(self, symbol, view, moment, success=True):
        with self.connection() as db:
            db.execute("INSERT OR REPLACE INTO assets VALUES(?,?)", (symbol, pack(view)))
            if success:
                db.execute("UPDATE watchlist SET last_success=? WHERE symbol=?", (iso(moment), symbol))

    def save_signals(self, records, webhook_enabled=False):
        new = 0
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            for record in records:
                if record["origin"] == "Forward" and not db.execute(
                    "SELECT 1 FROM watchlist WHERE symbol=? AND enabled=1", (record["symbol"],)
                ).fetchone():
                    continue
                row = db.execute("""
                    INSERT OR IGNORE INTO signals(id,symbol,source_id,origin,session,confirmed,body)
                    VALUES(?,?,?,?,?,?,?)
                    """, (record["id"], record["symbol"], record["source_id"], record["origin"],
                          record["session"], record["confirmed"], pack(record)))
                if not row.rowcount:
                    continue
                new += 1
                if record["confirmed"] and record["origin"] == "Forward":
                    payload = {"id": record["id"], "symbol": record["symbol"],
                               "type": "paper_research_signal", "session": record["session"],
                               "pattern": record["pattern"]}
                    db.execute("INSERT INTO alerts(id,payload,state,due) VALUES(?,?,?,?)", (
                        record["id"], pack(payload), "Queued" if webhook_enabled else "In app",
                        record["observed_at"]))
        return new

    def signal(self, identifier):
        with self.connection() as db:
            row = db.execute("SELECT body FROM signals WHERE id=?", (identifier,)).fetchone()
        return json.loads(row["body"]) if row else None

    def pending(self, symbol, source_id, origin=None):
        with self.connection() as db:
            sql = "SELECT body FROM signals WHERE symbol=? AND source_id=? AND outcome IS NULL"
            args = (symbol, source_id)
            if origin:
                sql += " AND origin=?"
                args += (origin,)
            return [json.loads(row["body"]) for row in db.execute(sql, args)]

    def confirm_outcome(self, identifier, outcome):
        with self.connection() as db:
            return db.execute("UPDATE signals SET outcome=? WHERE id=? AND outcome IS NULL",
                              (pack(outcome), identifier)).rowcount

    def due_alerts(self, now):
        with self.connection() as db:
            rows = db.execute("SELECT * FROM alerts WHERE state='Queued' AND due<=? ORDER BY due LIMIT 10",
                              (iso(now),)).fetchall()
        return [dict(row, payload=json.loads(row["payload"])) for row in rows]

    def alert_result(self, alert, now, delivered):
        attempts = alert["attempts"] + 1
        state = "Delivered" if delivered else "Failed" if attempts >= 6 else "Queued"
        due = now + timedelta(minutes=min(180, 5 * 2 ** attempts))
        with self.connection() as db:
            db.execute("UPDATE alerts SET attempts=?, state=?, due=?, delivered=? WHERE id=?",
                       (attempts, state, iso(due), iso(now) if delivered else None, alert["id"]))

    def snapshot(self):
        with self.connection() as db:
            db.execute("BEGIN")
            entries = [dict(row, enabled=bool(row["enabled"]))
                       for row in db.execute("SELECT * FROM watchlist ORDER BY rowid")]
            assets = {row["symbol"]: json.loads(row["body"]) for row in db.execute(
                "SELECT assets.* FROM assets JOIN watchlist USING (symbol)")}
            records = [dict(json.loads(row["body"]), outcome=json.loads(row["outcome"]) if row["outcome"] else None)
                       for row in db.execute("SELECT body,outcome FROM signals ORDER BY session DESC")]
            alerts = [dict(row, payload=json.loads(row["payload"])) for row in db.execute(
                "SELECT * FROM alerts ORDER BY rowid DESC LIMIT 100")]
            activity = [dict(row) for row in db.execute("SELECT * FROM activity ORDER BY id DESC LIMIT 100")]
            runs = [dict(row) for row in db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 35")]
        for entry in entries:
            entry["name"] = assets.get(entry["symbol"], {}).get("name") or ARCHIVE_NAMES.get(entry["symbol"])
        return {"watchlist": entries, "assets": assets, "signals": records[:1200], "alerts": alerts,
                "activity": activity, "runs": runs, "accuracy": accuracy(records)}

    def backup(self, destination):
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db, sqlite3.connect(destination) as backup:
            db.backup(backup)


def accuracy(records):
    result = {}
    for record in records:
        key = (record["symbol"], record["origin"], "Confirmed" if record["confirmed"] else "Unconfirmed")
        counts = result.setdefault(key, {
            "symbol": key[0], "origin": key[1], "confirmation": key[2],
            "count": 0, "hits": 0, "misses": 0, "flat": 0, "pending": 0, "insufficient": 0,
        })
        counts["count"] += 1
        outcome = record.get("outcome")
        bucket = {"Hit": "hits", "Miss": "misses", "Flat": "flat",
                  "Insufficient price coverage": "insufficient"}.get(
                      outcome["result"], "insufficient") if outcome else "pending"
        counts[bucket] += 1
    return list(result.values())
