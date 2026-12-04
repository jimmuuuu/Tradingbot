from datetime import date, datetime, timezone

import pytest

from signaldesk.fundamentals import (bls_events, issuer_outlook, reported_results, rss_items,
                                     safe_url, vendor_articles, vendor_events)
from signaldesk.providers import SourceError


def test_company_releases_keep_provenance_and_reject_xml_entities():
    raw = b"""<rss><channel><item><title>TTWO Reports Results</title>
    <pubDate>Mon, 09 Nov 2026 16:05:00 -0500</pubDate><link>https://ir.take2games.com/release</link>
    <description>Reiterates the outlook for Net Bookings of $8.0 to $8.2 billion.</description>
    </item></channel></rss>"""
    items = rss_items(raw, "Take-Two investor relations")
    assert items[0]["category"] == "Issuer release"
    assert items[0]["published"] == "2026-11-09T21:05:00+00:00"
    assert issuer_outlook(items)["guidance_summary"] == "Issuer projects net bookings of $8.0–$8.2 billion."
    with pytest.raises(SourceError):
        rss_items(b'<!DOCTYPE x [<!ENTITY y "blocked">]><rss>&y;</rss>', "XML mock")


def test_bls_calendar_filters_past_and_preserves_eastern_time():
    raw = b"""BEGIN:VCALENDAR
BEGIN:VEVENT
DTSTART;TZID=US-Eastern:20261210T083000
SUMMARY:Consumer Price Index
END:VEVENT
BEGIN:VEVENT
DTSTART;TZID=US-Eastern:20261130T083000
SUMMARY:Employment Situation
END:VEVENT
END:VCALENDAR"""
    items = bls_events(raw, datetime(2026, 12, 4, tzinfo=timezone.utc))
    assert len(items) == 1
    assert items[0]["time"] == "2026-12-10T13:30:00+00:00"


def test_sec_results_compare_same_metric_and_ignore_future_filings():
    rows = [
        {"start":"2025-07-01","end":"2025-09-30","filed":"2025-11-05","val":100,"form":"10-Q"},
        {"start":"2026-07-01","end":"2026-09-30","filed":"2026-11-05","val":120,"form":"10-Q"},
        {"start":"2026-07-01","end":"2026-09-30","filed":"2027-02-04","val":130,"form":"10-Q"},
        {"start":"2026-04-01","end":"2026-09-30","filed":"2026-11-05","val":230,"form":"10-Q"},
    ]
    data = {"facts":{"us-gaap":{"Revenues":{"units":{"USD":rows}}}}}
    item = reported_results(data, [], date(2026,12,4))[0]
    assert item["value"] == 120
    assert item["prior_year"] == 100
    assert item["yoy"] == pytest.approx(.2)


def test_reporting_speculation_and_projected_earnings_are_separate():
    rows = [
        {"title":"TTWO might release a new game","article_url":"https://example.com/rumor",
         "published_utc":"2026-12-02T12:00:00Z"},
        {"title":"TTWO publishes new release","article_url":"https://example.com/published",
         "published_utc":"2026-12-02T12:00:00Z"},
    ]
    items = vendor_articles(rows,datetime(2026,12,4,tzinfo=timezone.utc))
    assert [item["category"] for item in items] == ["Commentary / unconfirmed","Reporting"]
    upcoming, actual = vendor_events([
        {"date":"2027-02-01","date_status":"projected","estimated_eps":1.2},
        {"date":"2026-11-05","date_status":"confirmed","actual_eps":1.1,"estimated_eps":1.0},
    ],date(2026,12,4))
    assert upcoming[0]["projected"] and upcoming[0]["actual_eps"] is None
    assert actual[0]["actual_eps"] == 1.1
    assert safe_url("javascript:alert(1)") is None
    assert safe_url("https://name@example.com/") is None
