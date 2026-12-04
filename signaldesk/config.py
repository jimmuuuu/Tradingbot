from dataclasses import dataclass
from pathlib import Path
import json
import os
import re

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_WATCHLIST = ROOT / "config" / "watchlist.json"
INTERVALS = (60, 180, 360, 720, 1440)
MAX_WATCHLIST = 20

# Used for readable initial labels and for matching unfamiliar issuer names.
ARCHIVE_NAMES = {
    "TTWO": "Take-Two Interactive Software",
    "EA": "Electronic Arts",
    "AAPL": "Apple",
    "MSFT": "Microsoft",
    "NVDA": "NVIDIA",
    "AMD": "Advanced Micro Devices",
    "SPY": "SPDR S&P 500 ETF",
    "QQQ": "Invesco QQQ Trust",
}


def normalize_symbol(value):
    if not isinstance(value, str):
        raise ValueError("Enter a US-listed ticker.")
    symbol = value.strip().upper()
    if not re.fullmatch(r"[A-Z][A-Z0-9]{0,5}(?:[.-][A-Z0-9]{1,2})?", symbol):
        raise ValueError("Enter a ticker such as TTWO or BRK.B.")
    return symbol


def watch_entry(value):
    if not isinstance(value, dict):
        raise ValueError("Each watchlist entry must be an object.")
    enabled = value.get("enabled", True)
    interval = value.get("interval_minutes", 60)
    if type(enabled) is not bool or type(interval) is not int or interval not in INTERVALS:
        raise ValueError("Choose a supported monitoring interval and status.")
    return {"symbol": normalize_symbol(value.get("symbol")), "enabled": enabled,
            "interval_minutes": interval}


def load_watchlist(path):
    contents = json.loads(Path(path).read_text(encoding="utf-8"))
    entries = contents.get("stocks") if isinstance(contents, dict) else None
    if not isinstance(entries, list) or len(entries) > MAX_WATCHLIST:
        raise ValueError(f"Watchlist must include up to {MAX_WATCHLIST} stocks.")
    result = [watch_entry(entry) for entry in entries]
    if len({entry["symbol"] for entry in result}) != len(result):
        raise ValueError("Watchlist contains duplicate tickers.")
    return result


@dataclass(frozen=True)
class Settings:
    database: Path
    massive_key: str = ""
    sec_agent: str = "SignalDesk Research (https://github.com/jimmuuuu)"
    eod_lag: int = 120
    massive_earnings: bool = False
    massive_guidance: bool = False
    webhook_url: str = ""
    webhook_token: str = ""
    scheduler: str = "local"

    @classmethod
    def from_env(cls, database=None):
        lag = int(os.getenv("MASSIVE_EOD_LAG_MINUTES") or "120")
        if not 0 <= lag <= 1440:
            raise ValueError("MASSIVE_EOD_LAG_MINUTES must be between 0 and 1440.")
        return cls(
            database=Path(database or os.getenv("SIGNALDESK_DB") or "runtime/signaldesk.sqlite"),
            massive_key=os.getenv("MASSIVE_API_KEY", ""),
            sec_agent=os.getenv("SEC_USER_AGENT") or cls.sec_agent,
            eod_lag=lag,
            massive_earnings=os.getenv("MASSIVE_EARNINGS", "") in {"1", "true"},
            massive_guidance=os.getenv("MASSIVE_GUIDANCE", "") in {"1", "true"},
            webhook_url=os.getenv("SIGNAL_WEBHOOK_URL", ""),
            webhook_token=os.getenv("SIGNAL_WEBHOOK_TOKEN", ""),
            scheduler=os.getenv("SIGNALDESK_SCHEDULER", "local"),
        )
