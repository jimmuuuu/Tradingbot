"""Retrieve published sources and distinguish issuer facts from projections."""
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from functools import lru_cache
import gzip
from html import unescape
import json
import re
from urllib.parse import urlsplit

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from .assessment import finite_number
from .config import ROOT
from .market import ET, UTC, iso, local_date
from .providers import Http, MassiveProvider, SourceError

SEC_COMPANIES = "https://www.sec.gov/files/company_tickers.json"
BLS_CALENDAR = "https://www.bls.gov/schedule/news_release/bls.ics"
BLS_PAGE = "https://www.bls.gov/schedule/"
BEA_SCHEDULE = "https://www.bea.gov/news/schedule"
FED_CALENDAR = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
RESEARCH_AGENT = "SignalDesk Research (https://github.com/jimmuuuu/Tradingbot)"
TTWO_IR = "https://ir.take2games.com"
PEERS = {"TTWO": "EA", "NVDA": "AMD", "AMD": "NVDA"}
SEC_FORMS = {"8-K", "10-Q", "10-K", "6-K", "20-F"}
MAJOR_REPORTS = ("Consumer Price Index", "Employment Situation", "Producer Price Index",
                 "Job Openings and Labor Turnover Survey")


def clean(value, length=280):
    value = unescape(re.sub(r"<[^>]+>", " ", str(value or "")))
    return " ".join(value.split())[:length]


def safe_url(value):
    if not isinstance(value, str):
        return None
    try:
        parts = urlsplit(value)
        return value if parts.scheme == "https" and parts.hostname and not parts.username else None
    except ValueError:
        return None


def parse_date(value):
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        return None


def parse_stamp(value):
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return moment if moment.tzinfo is not None else None
    except (ValueError, TypeError, AttributeError):
        return None


def rss_items(raw, source):
    try:
        document = ElementTree.fromstring(raw)
    except (ElementTree.ParseError, DefusedXmlException, ValueError):
        raise SourceError(f"{source} returned invalid RSS.") from None
    result = []
    for item in document.findall("./channel/item"):
        try:
            moment = parsedate_to_datetime(item.findtext("pubDate") or "")
            url = safe_url(item.findtext("link"))
            title = clean(item.findtext("title"), 190)
            if not url or not title or moment.tzinfo is None:
                continue
        except (ValueError, TypeError, OverflowError):
            continue
        result.append({"title": title, "url": url, "published": iso(moment),
                       "date": local_date(moment).isoformat(), "source": source,
                       "category": "Issuer release", "excerpt": clean(item.findtext("description"))})
    return result


def bls_events(raw, now):
    unfolded = re.sub(r"\r?\n[ \t]", "", raw.decode("utf-8", "replace"))
    result = []
    for segment in unfolded.split("BEGIN:VEVENT")[1:]:
        title = re.search(r"^SUMMARY:(.+)$", segment, re.M)
        stamp = re.search(r"^DTSTART(?:;[^:]*)?:(\d{8}T\d{6}Z?)", segment, re.M)
        if not title or not stamp or not title.group(1).strip().startswith(MAJOR_REPORTS):
            continue
        value = stamp.group(1)
        try:
            moment = datetime.strptime(value.rstrip("Z"), "%Y%m%dT%H%M%S")
        except ValueError:
            continue
        moment = moment.replace(tzinfo=UTC if value.endswith("Z") else ET)
        if now <= moment <= now + timedelta(days=45):
            result.append({"title": title.group(1).strip(), "date": local_date(moment).isoformat(),
                           "time": iso(moment), "url": BLS_PAGE, "source": "U.S. Bureau of Labor Statistics"})
    return sorted(result, key=lambda item: item["time"])[:8]



@lru_cache(maxsize=1)
def bundled_directory():
    with gzip.open(ROOT / "sample" / "sec-directory.json.gz", "rt", encoding="utf-8") as file:
        return json.load(file)


@lru_cache(maxsize=1)
def bundled_research():
    return json.loads((ROOT / "sample" / "official-fallback.json").read_text(encoding="utf-8"))


def issuer_filings(raw, today):
    try:
        document = ElementTree.fromstring(raw)
    except (ElementTree.ParseError, DefusedXmlException, ValueError):
        raise SourceError("Take-Two's filing feed returned invalid RSS.") from None
    result = []
    for item in document.findall("./channel/item"):
        label = clean(item.findtext("title"), 180)
        form, _, title = label.partition(": ")
        url = safe_url(item.findtext("link"))
        try:
            day = datetime.strptime(item.findtext("pubDate", ""), "%m/%d/%y").date()
        except ValueError:
            continue
        if form in SEC_FORMS and url and 0 <= (today - day).days <= 210:
            result.append({"title": title or form, "form": form, "date": day.isoformat(),
                           "source": "Take-Two IR · SEC filing copy", "url": url})
    return sorted(result, key=lambda row: row["date"], reverse=True)[:10]


def bea_events(raw, now):
    page = raw.decode("utf-8", "replace")
    year = re.search(r'<th[^>]+id="view-field-scheduled-release-date-1-table-column"[^>]*>Year (20\d{2})<', page)
    if year is None:
        raise SourceError("The BEA schedule format was unavailable.")
    selected = []
    for row in re.findall(r"<tr[^>]+scheduled-releases-type-press[^>]*>(.*?)</tr>", page, re.S):
        day = re.search(r'<div class="release-date">(.*?)</div>', row, re.S)
        time = re.search(r'<small class="text-muted">(.*?)</small>', row, re.S)
        title = re.search(r'<td class="release-title[^"]*"[^>]*>(.*?)</td>', row, re.S)
        if not day or not time or not title:
            continue
        title = clean(title.group(1), 175)
        if not title.startswith(("GDP", "Gross Domestic Product", "Personal Income and Outlays")):
            continue
        try:
            stamp = f"{year.group(1)} {clean(day.group(1))} {clean(time.group(1))}"
            moment = datetime.strptime(stamp, "%Y %B %d %I:%M %p").replace(tzinfo=ET)
        except ValueError:
            continue
        if now <= moment <= now + timedelta(days=45):
            selected.append({"title": title, "date": local_date(moment).isoformat(), "time": iso(moment),
                             "url": BEA_SCHEDULE, "source": "U.S. Bureau of Economic Analysis"})
    return selected


def fed_events(raw, today):
    page = raw.decode("utf-8", "replace")
    sections = re.split(r"(20\d{2}) FOMC Meetings", page)
    if len(sections) < 3:
        raise SourceError("The FOMC calendar format was unavailable.")
    result = []
    for year, section in zip(sections[1::2], sections[2::2]):
        if int(year) not in (today.year, today.year + 1):
            continue
        meetings = re.findall(
            r'class="[^"]*fomc-meeting__month[^"]*"[^>]*>(.*?)</div>.*?'
            r'class="[^"]*fomc-meeting__date[^"]*"[^>]*>(.*?)</div>', section, re.S)
        for month, days in meetings:
            ending_days = re.findall(r"\d{1,2}", clean(days))
            if not ending_days:
                continue
            try:
                day = datetime.strptime(f"{year} {clean(month)} {ending_days[-1]}", "%Y %B %d").date()
            except ValueError:
                continue
            if 0 <= (day - today).days <= 45:
                result.append({"title": "FOMC meeting conclusion", "date": day.isoformat(), "time": None,
                               "url": FED_CALENDAR, "source": "Federal Reserve"})
    return result


def sec_url(cik, accession, document):
    if (not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession or "")
            or not re.fullmatch(r"[A-Za-z0-9_.-]+", document or "")):
        return None
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{document}"


def filings_from(data, cik, today):
    filing = data.get("filings", {}).get("recent", {})
    rows = zip(*(filing.get(key, []) for key in
                 ("form", "filingDate", "accessionNumber", "primaryDocument", "primaryDocDescription")))
    result = []
    for form, filed, accession, filename, description in rows:
        day = parse_date(filed)
        if form not in SEC_FORMS or day is None or not 0 <= (today - day).days <= 210:
            continue
        url = sec_url(cik, accession, filename)
        if url:
            result.append({"title": clean(description, 150) or f"Form {form}", "form": form,
                           "date": filed, "source": "SEC EDGAR", "url": url})
    return sorted(result, key=lambda item: item["date"], reverse=True)[:10]


def reported_results(data, filings, today):
    gaap = data.get("facts", {}).get("us-gaap", {})
    groups = (
        ("Revenue", "USD", ("RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet", "Revenues")),
        ("Diluted EPS", "USD/shares", ("EarningsPerShareDiluted",)),
    )
    result = []
    for label, unit, elements in groups:
        metric_points = []
        for name in elements:
            points = {}
            for row in gaap.get(name, {}).get("units", {}).get(unit, []):
                start, end, filed = (parse_date(row.get(key)) for key in ("start", "end", "filed"))
                value = finite_number(row.get("val"))
                if (not start or not end or not filed or not end <= filed <= today
                        or not 72 <= (end - start).days <= 115 or value is None
                        or row.get("form") not in {"10-Q", "10-K", "20-F"}):
                    continue
                if end not in points or filed > points[end][0]:
                    points[end] = filed, value
            if not points:
                continue
            latest = max(points)
            filed, value = points[latest]
            comparisons = [point for point in points if 355 <= (latest - point).days <= 375]
            prior = points[max(comparisons)][1] if comparisons else None
            report = next((item for item in filings if item["date"] == filed.isoformat()
                           and item["form"] in {"10-Q", "10-K", "20-F"}), None)
            metric_points.append({"label": label, "value": value, "prior_year": prior,
                                  "yoy": (value / prior - 1) if prior and prior > 0 else None,
                                  "period_end": latest.isoformat(), "filed": filed.isoformat(),
                                  "url": report["url"] if report else None, "source": "SEC EDGAR"})
        if metric_points:
            result.append(max(metric_points, key=lambda item: item["period_end"]))
    return result


def vendor_articles(rows, now, peer=None):
    result = []
    for row in rows:
        url, published = safe_url(row.get("article_url")), parse_stamp(row.get("published_utc"))
        title = clean(row.get("title"), 190)
        if not title or not url or not published or published > now:
            continue
        category = "Reporting"
        if re.search(r"\b(rumou?rs?|reportedly|could|might|speculation|predicts|opinion)\b", title, re.I):
            category = "Commentary / unconfirmed"
        result.append({"title": title, "url": url, "published": iso(published),
                       "date": local_date(published).isoformat(), "category": category,
                       "source": clean((row.get("publisher") or {}).get("name"), 65) or "Massive News",
                       "peer": peer})
    return result


def vendor_events(rows, today):
    future, results = [], []
    for row in rows:
        day = parse_date(row.get("date"))
        if day is None:
            continue
        record = {
            "date": day.isoformat(), "projected": row.get("date_status") != "confirmed",
            "title": "Earnings release", "source": "Benzinga via Massive",
            "url": "https://massive.com/docs/rest/partners/benzinga/earnings",
            "actual_eps": finite_number(row.get("actual_eps")),
            "estimated_eps": finite_number(row.get("estimated_eps")),
            "actual_revenue": finite_number(row.get("actual_revenue")),
            "estimated_revenue": finite_number(row.get("estimated_revenue")),
            "eps_method": clean(row.get("eps_method"), 20),
            "revenue_method": clean(row.get("revenue_method"), 20),
            "period": clean(f"{row.get('fiscal_period') or ''} {row.get('fiscal_year') or ''}", 18),
        }
        if day >= today and record["actual_eps"] is None and record["actual_revenue"] is None:
            future.append(record)
        elif day <= today and (record["actual_eps"] is not None or record["actual_revenue"] is not None):
            results.append(record)
    return sorted(future, key=lambda x: x["date"]), sorted(results, key=lambda x: x["date"], reverse=True)


def vendor_guidance(rows, today):
    result = []
    for row in rows:
        day = parse_date(row.get("date"))
        if day is None or day > today:
            continue
        fields = {f"{prefix}_{metric}_guidance": finite_number(row.get(f"{prefix}_{metric}_guidance"))
                  for prefix in ("min", "max", "estimated", "previous_min", "previous_max")
                  for metric in ("eps", "revenue")}
        if not any(fields[f"{bound}_{metric}_guidance"] is not None
                   for bound in ("min", "max") for metric in ("eps", "revenue")):
            continue
        result.append({"date": day.isoformat(), "source": "Benzinga via Massive", **fields,
                       "url": "https://massive.com/docs/rest/partners/benzinga/corporate-guidance",
                       "period": clean(f"{row.get('fiscal_period') or ''} {row.get('fiscal_year') or ''}", 18),
                       "eps_method": clean(row.get("eps_method"), 20),
                       "revenue_method": clean(row.get("revenue_method"), 20)})
    return sorted(result, key=lambda x: x["date"], reverse=True)


def issuer_outlook(news):
    release = next((item for item in news
                    if re.search(r"outlook|guidance", item.get("excerpt", ""), re.I)
                    and re.search(r"reports results|financial results", item["title"], re.I)), None)
    if not release:
        return None
    booking_range = re.search(
        r"Net Bookings of \$(\d+(?:\.\d+)?)\s+(?:to|[–-])\s*\$(\d+(?:\.\d+)?)\s+(billion|million)\b",
        release["excerpt"], re.I)
    summary = ""
    if booking_range:
        low, high, units = booking_range.groups()
        summary = f"Issuer projects net bookings of ${low}–${high} {units.lower()}."
    return {**release, "excerpt": "", "guidance_summary": summary}


def model_facts(reports, guidance, figures, today):
    facts = []
    revenue = next((item for item in figures if item["label"] == "Revenue"), None)
    if revenue and revenue["yoy"] is not None:
        yoy = revenue["yoy"]
        if abs(yoy) >= .05 and (today - date.fromisoformat(revenue["filed"])).days <= 45:
            facts.append({"text": f"Quarterly revenue was {abs(yoy):.1%} "
                          f"{'higher' if yoy > 0 else 'lower'} year over year in the SEC filing.",
                          "weight": .22 if yoy > 0 else -.22, "kind": "Reported results",
                          "url": revenue["url"]})
    if reports and (today - date.fromisoformat(reports[0]["date"])).days <= 45:
        report = reports[0]
        for metric, label in (("eps", "EPS"), ("revenue", "revenue")):
            actual, estimate = report[f"actual_{metric}"], report[f"estimated_{metric}"]
            if actual is not None and estimate is not None and estimate != 0 and report[f"{metric}_method"]:
                surprise = (actual - estimate) / abs(estimate)
                if abs(surprise) >= .02:
                    facts.append({"text": f"Reported {label} was {abs(surprise):.1%} "
                                  f"{'above' if surprise > 0 else 'below'} the analyst estimate.",
                                  "weight": .3 if surprise > 0 else -.3, "kind": "Earnings",
                                  "url": report["url"]})
    if guidance and (today - date.fromisoformat(guidance[0]["date"])).days <= 45:
        item = guidance[0]
        lo, hi = item["min_revenue_guidance"], item["max_revenue_guidance"]
        prior_lo, prior_hi = item["previous_min_revenue_guidance"], item["previous_max_revenue_guidance"]
        if None not in (lo, hi, prior_lo, prior_hi) and item["revenue_method"] and prior_lo + prior_hi > 0:
            revision = (lo + hi) / (prior_lo + prior_hi) - 1
            if abs(revision) >= .02:
                facts.append({"text": f"The issuer revised the revenue guidance midpoint "
                              f"{'up' if revision > 0 else 'down'} {abs(revision):.1%}.",
                              "weight": .25 if revision > 0 else -.25, "kind": "Guidance",
                              "url": item["url"]})
    return facts


def research(settings, cache, symbol, now, provider=None, http=None):
    http = http or Http()
    today = local_date(now)
    headers = {"User-Agent": settings.sec_agent}
    statuses = {}

    def source(name, key, minutes, fetch, empty, fallback_at=None):
        return cached_source(cache, name, key, minutes, fetch, empty, now, statuses, fallback_at)

    fallback = bundled_research()
    directory = bundled_directory()

    companies = source("SEC ticker directory", "sec:companies", 1440,
                       lambda: {entry["ticker"]: {"cik": str(entry["cik_str"]).zfill(10),
                                                "name": entry["title"]}
                                for entry in http.json(SEC_COMPANIES, "SEC ticker directory", headers).values()},
                       directory["tickers"], directory["as_of"])
    issuer = companies.get(symbol) or companies.get(symbol.replace(".", "-"), {})
    cik = issuer.get("cik")
    filings, figures, industry = [], [], ""
    if cik:
        data = source("SEC filings", f"sec:submissions:{cik}", 180,
                      lambda: http.json(f"https://data.sec.gov/submissions/CIK{cik}.json",
                                        "SEC submissions", headers), {})
        filings = filings_from(data, cik, today)
        industry = clean(data.get("sicDescription"), 90)
        local_figures = [item for item in fallback.get(symbol, {}).get("figures", [])
                         if date.fromisoformat(item["filed"]) <= today]
        figures = source("SEC financials", f"sec:financials:{cik}", 360,
                         lambda: reported_results(http.json(
                             f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json",
                             "SEC financials", headers), filings, today), local_figures,
                         fallback["checked_at"] if local_figures else None)
    else:
        statuses["SEC filings"] = {"state": "limited", "message": "No SEC issuer record was found."}

    news, upcoming, earnings, guidance, industry_news = [], [], [], [], []
    issuer_guidance = None
    if symbol == "TTWO":
        if not filings:
            filings = source("Issuer filing feed", "ir:ttwo:filings", 180,
                             lambda: issuer_filings(http.read(TTWO_IR + "/rss/sec-filings.xml?items=15",
                                                              "Take-Two filing feed"), today), [])
        news = source("Take-Two investor relations", "ir:ttwo:news", 90,
                      lambda: rss_items(http.read(TTWO_IR + "/rss/news-releases.xml?items=15",
                                                  "Take-Two IR news"), "Take-Two investor relations"), [])
        news = [item for item in news if parse_stamp(item["published"]) <= now]
        events = source("Take-Two earnings events", "ir:ttwo:events", 90,
                        lambda: rss_items(http.read(TTWO_IR + "/rss/events.xml", "Take-Two IR events"),
                                          "Take-Two investor relations"), [])
        upcoming = [dict(item, projected=False) for item in events
                    if parse_stamp(item["published"]) >= now and re.search(r"earnings|financial results", item["title"], re.I)]
        issuer_guidance = issuer_outlook(news)
        industry_news = [{**item, "excerpt": ""} for item in news
                         if re.search(r"games?|entertainment|launch", item["title"], re.I)][:5]

    if isinstance(provider, MassiveProvider):
        news += source("Company news", f"massive:news:{symbol}", 90,
                       lambda: vendor_articles(provider.news(symbol, today), now), [])
        peer = PEERS.get(symbol)
        if peer:
            industry_news += source("Industry peer news", f"massive:news:{peer}:peer", 180,
                                    lambda: vendor_articles(provider.news(peer, today), now, peer), [])
        if settings.massive_earnings:
            recent_earnings = source("Analyst and earnings data", f"benzinga:earnings:{symbol}", 120,
                                     lambda: provider.earnings(symbol, today), [])
            vendor_dates, earnings = vendor_events(recent_earnings, today)
            upcoming += vendor_dates
        if settings.massive_guidance:
            latest_guidance = source("Structured company guidance", f"benzinga:guidance:{symbol}", 180,
                                     lambda: provider.guidance(symbol, today), [])
            guidance = vendor_guidance(latest_guidance, today)

    macro = source("BLS release calendar", "bls:events", 240,
                   lambda: bls_events(http.read(BLS_CALENDAR, "BLS calendar"), now),
                   fallback["bls"], fallback["checked_at"])
    macro = list(macro) + source("BEA release calendar", "bea:events", 240,
                               lambda: bea_events(http.read(BEA_SCHEDULE, "BEA release schedule",
                                                           {"User-Agent": RESEARCH_AGENT}), now), [])
    macro += source("Federal Reserve calendar", "fed:events", 240,
                    lambda: fed_events(http.read(FED_CALENDAR, "FOMC calendar",
                                                {"User-Agent": RESEARCH_AGENT}), today), [])
    macro = sorted((event for event in macro
                    if date.fromisoformat(event["date"]) >= today
                    and (event["time"] is None or parse_stamp(event["time"]) >= now)),
                   key=lambda event: (event["date"], event["time"] or ""))
    upcoming = sorted(upcoming, key=lambda item: (item["date"], item["projected"],
                                                 item["source"] != "Take-Two investor relations"))
    upcoming_event = upcoming[0] if upcoming else None
    upcoming_estimate = next((item for item in upcoming if item.get("estimated_eps") is not None
                              or item.get("estimated_revenue") is not None), None)
    if upcoming_estimate and upcoming_event and upcoming_estimate["date"] != upcoming_event["date"]:
        upcoming_estimate = None
    earnings_risk = upcoming_event and (date.fromisoformat(upcoming_event["date"]) - today).days <= 2
    macro_risk = any((date.fromisoformat(item["date"]) - today).days <= 2 for item in macro)
    ordered = sorted({item["url"]: item for item in news}.values(),
                     key=lambda item: item["published"], reverse=True)
    return {
        "company": issuer.get("name"), "industry": industry, "checked_at": iso(now),
        "news": [{**item, "excerpt": ""} for item in ordered[:10]],
        "industry_news": industry_news[:8], "filings": filings, "figures": figures,
        "upcoming_earnings": upcoming_event, "analyst_expectation": upcoming_estimate,
        "earnings_results": earnings[:3], "guidance": guidance[:3], "issuer_guidance": issuer_guidance,
        "events": macro, "event_risk": bool(earnings_risk or macro_risk),
        "facts_for_model": model_facts(earnings, guidance, figures, today), "sources": statuses,
    }


def cached_source(cache, name, key, minutes, fetch, empty, now, statuses, fallback_at=None):
    stored = cache.cached(key)
    if stored and (now - parse_stamp(stored[0])).total_seconds() / 60 < minutes:
        statuses[name] = {"state": "ok", "checked_at": stored[0]}
        return stored[1]
    try:
        value = fetch()
        cache.set_cache(key, iso(now), value)
    except (SourceError, KeyError, TypeError, AttributeError, ValueError) as error:
        message = str(error) if isinstance(error, SourceError) else f"{name} format was unavailable."
        checked = stored[0] if stored else fallback_at
        statuses[name] = {"state": "cached" if checked else "unavailable", "message": message,
                          "checked_at": checked}
        return stored[1] if stored else empty
    statuses[name] = {"state": "ok", "checked_at": iso(now)}
    return value
