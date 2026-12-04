"""Data adapters. Credentials are sent only to the configured provider."""
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta
import json
import logging
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .config import ROOT, normalize_symbol
from .market import Bar, ET, UTC, completed_bars

MASSIVE = "Massive · US daily aggregates"
MASSIVE_ID = "massive"
ARCHIVE = "Boris Marjanovic · CC0 US equities archive"
ARCHIVE_ID = "cc0-archive"
ARCHIVE_LINK = "https://www.kaggle.com/datasets/borismarjanovic/price-volume-data-for-all-us-stocks-etfs"
MAX_RESPONSE = 20 * 1024 * 1024
LOG = logging.getLogger(__name__)


class SourceError(RuntimeError):
    """Sanitized upstream failure safe for logs and dashboard."""


class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        upstream, target = urlsplit(req.full_url), urlsplit(newurl)
        if req.has_header("Authorization") or req.has_header("Idempotency-key"):
            raise SourceError("A credentialed endpoint requested a redirect.")
        if target.scheme != "https" or target.hostname != upstream.hostname:
            raise SourceError("The source requested an unexpected redirect.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Http:
    def __init__(self, timeout=12):
        self.timeout = timeout
        self.opener = build_opener(SafeRedirect)

    def read(self, url, label, headers=None, payload=None, attempts=3):
        headers = {"User-Agent": "SignalDesk/1.0 (market research)", **(headers or {})}
        body = json.dumps(payload).encode() if payload is not None else None
        request = Request(url, data=body, headers=headers)
        for attempt in range(attempts):
            delay = 2 ** attempt
            try:
                with self.opener.open(request, timeout=self.timeout) as response:
                    data = response.read(MAX_RESPONSE + 1)
                    if len(data) > MAX_RESPONSE:
                        raise SourceError(f"{label} returned an oversized response.")
                    return data
            except HTTPError as error:
                problem = f"{label} returned HTTP {error.code}."
                retry = error.code in {408, 429, 500, 502, 503, 504}
                retry_after = error.headers.get("Retry-After", "")
                if retry_after.isdigit():
                    if int(retry_after) > 15:
                        raise SourceError(problem) from None
                    delay = max(delay, int(retry_after))
            except (URLError, TimeoutError, OSError, ValueError):
                problem = f"{label} could not be reached."
                retry = True
            if not retry or attempt + 1 == attempts:
                raise SourceError(problem) from None
            time.sleep(delay)
        raise SourceError(f"{label} could not be reached.")

    def json(self, url, label, headers=None):
        try:
            return json.loads(self.read(url, label, headers=headers))
        except (UnicodeError, ValueError):
            raise SourceError(f"{label} returned invalid JSON.") from None


@dataclass(slots=True)
class PriceSeries:
    bars: list[Bar]
    source_id: str
    source: str
    source_url: str
    adjustment: str


class ArchiveProvider:
    def __init__(self, directory=None):
        self.directory = Path(directory) if directory else ROOT / "sample"

    def bars(self, symbol, latest_session):
        symbol = normalize_symbol(symbol)
        file = self.directory / f"{symbol}.csv"
        if not file.is_file():
            raise SourceError(f"The CC0 archive has no bundled data for {symbol}.")
        with file.open(newline="", encoding="utf-8") as csvfile:
            source = csv.DictReader(csvfile)
            bars = [Bar(row["Date"], *(float(row[name]) for name in (
                "Open", "High", "Low", "Close", "Volume"))) for row in source]
        return PriceSeries(completed_bars(bars, latest_session), ARCHIVE_ID, ARCHIVE,
                           ARCHIVE_LINK, "Dividend- and split-adjusted by the archive publisher.")


class MassiveProvider:
    def __init__(self, key, http=None):
        self.http = http or Http()
        self.headers = {"Authorization": f"Bearer {key}"}

    def get(self, path, label, **query):
        url = "https://api.massive.com" + path
        if query:
            url += "?" + urlencode(query)
        response = self.http.json(url, label, self.headers)
        if not isinstance(response, dict) or response.get("status") in {"ERROR", "NOT_AUTHORIZED"}:
            raise SourceError(f"{label} did not return usable data.")
        return response

    def bars(self, symbol, latest_session):
        symbol = normalize_symbol(symbol)
        start = (datetime.fromisoformat(latest_session).date() - timedelta(days=718)).isoformat()
        response = self.get(f"/v2/aggs/ticker/{symbol}/range/1/day/{start}/{latest_session}",
                            "Massive daily prices", adjusted="true", sort="asc", limit=50000)
        bars = []
        for row in response.get("results") or []:
            try:
                day = datetime.fromtimestamp(row["t"] / 1000, UTC).astimezone(ET).date()
                bars.append(Bar(day.isoformat(), *(float(row[field]) for field in "ohlcv")))
            except (KeyError, ValueError, TypeError, OverflowError, OSError):
                LOG.warning("Ignored a malformed daily bar for %s", symbol)
        bars = completed_bars(bars, latest_session)
        if not bars:
            raise SourceError(f"Massive returned no completed daily bars for {symbol}.")
        return PriceSeries(
            bars, MASSIVE_ID, MASSIVE, "https://massive.com/docs/rest/stocks/aggregates/custom-bars",
            "Split-adjusted OHLCV. Dividend returns are excluded."
        )

    def news(self, symbol, today):
        start = (today - timedelta(days=30)).isoformat()
        return self.get("/v2/reference/news", "Massive company news", ticker=symbol,
                        **{"published_utc.gte": start}, limit=12, order="desc",
                        sort="published_utc").get("results") or []

    def earnings(self, symbol, today):
        return self.get("/benzinga/v1/earnings", "Benzinga earnings", ticker=symbol,
                        **{"date.gte": (today - timedelta(days=185)).isoformat(),
                           "date.lte": (today + timedelta(days=120)).isoformat()},
                        limit=12, sort="date.desc").get("results") or []

    def guidance(self, symbol, today):
        return self.get("/benzinga/v1/guidance", "Benzinga guidance", ticker=symbol,
                        **{"date.gte": (today - timedelta(days=185)).isoformat(),
                           "date.lte": today.isoformat()}, limit=12,
                        sort="date.desc").get("results") or []


def provider_for(settings):
    return MassiveProvider(settings.massive_key) if settings.massive_key else ArchiveProvider()
