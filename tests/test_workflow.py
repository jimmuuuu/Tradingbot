from dataclasses import replace
from datetime import datetime, timezone
import json

import pytest

from signaldesk.__main__ import licensed_in, write_json
from signaldesk.config import DEFAULT_WATCHLIST, Settings, load_watchlist
from signaldesk.providers import MASSIVE_ID, ArchiveProvider, SourceError
from signaldesk.storage import Store
from signaldesk.web import create_app
from signaldesk.worker import acquire_run, dashboard_snapshot, deliver_alerts, due_at, run_analysis, selected_entries


def at(stamp):
    return datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc)


@pytest.fixture
def app_state(tmp_path):
    settings = Settings(tmp_path / "test.sqlite")
    return Store(settings.database, load_watchlist(DEFAULT_WATCHLIST)), settings


def test_schedule_skips_paused_and_uses_eligible_github_window(app_state):
    store, _ = app_state
    store.attempt("TTWO", at("2026-12-04T10:32:00"))
    entry = store.watchlist()[0]
    assert due_at(entry) == at("2026-12-04T11:32:00")
    assert due_at(entry, github=True) == at("2026-12-04T11:17:00")
    assert not selected_entries([entry], at("2026-12-04T11:17:00"), False)
    assert selected_entries([entry], at("2026-12-04T11:17:00"), False, github=True)
    entry["enabled"] = False
    assert not selected_entries([entry], at("2026-12-04T12:00:00"), True, github=True)


def test_archive_pipeline_persists_history_errors_and_exports(app_state, tmp_path):
    store, settings = app_state
    now = lambda: at("2026-12-04T16:00:00")
    result = run_analysis(store, settings, force=True, offline=True, clock=now)
    assert result == {"busy":False,"processed":1,"errors":0,"due":1}
    state = dashboard_snapshot(store,settings,now)
    assert state["assets"]["TTWO"]["prices"]["mode"] == "Archive"
    assert state["assets"]["TTWO"]["assessment"]["samples"] > 85
    assert len(state["signals"]) == 25
    assert not state["alerts"] and not licensed_in(state)
    run_analysis(store, settings, force=True, offline=True, clock=now)
    assert len(store.snapshot()["signals"]) == 25
    path = tmp_path / "snapshot.json"
    write_json(path,state)
    assert json.loads(path.read_text())["accuracy"] == state["accuracy"]
    store.backup(tmp_path / "backup.sqlite")
    assert len(Store(tmp_path / "backup.sqlite").snapshot()["signals"]) == 25
    store.add_stock({"symbol":"NOFILE","enabled":True,"interval_minutes":60})
    failed = run_analysis(store, settings, force=True, offline=True, clock=now)
    assert failed["errors"] == 1
    assert store.asset("NOFILE")["prices"] is None
    assert store.asset("TTWO")["prices"]["close"] == 115.68


def test_forward_signal_is_deduplicated_and_webhook_retries(app_state, monkeypatch):
    store, settings = app_state
    settings = replace(settings, massive_key="test", webhook_url="https://example.org/signals",
                       webhook_token="test-sink-token")
    now = lambda: at("2017-11-08T23:45:00")

    class ForwardFixture(ArchiveProvider):
        def bars(self, symbol, latest_session):
            return replace(super().bars(symbol, latest_session), source_id=MASSIVE_ID)

    class Sink:
        def __init__(self, succeed):
            self.succeed = succeed
            self.calls = []

        def read(self, url, label, headers, payload, attempts):
            self.calls.append((url, headers, payload))
            if not self.succeed:
                raise SourceError("Local test receiver returned HTTP 503.")

    trouble = Sink(False)
    real_deliver = deliver_alerts
    monkeypatch.setattr("signaldesk.worker.research",lambda *args, **kwargs: {})
    monkeypatch.setattr("signaldesk.worker.deliver_alerts",lambda *args: real_deliver(*args,http=trouble))
    provider = ForwardFixture()
    first = run_analysis(store, settings, force=True, clock=now, provider=provider)
    assert first["errors"] == 0
    signals = [record for record in store.snapshot()["signals"] if record["origin"] == "Forward"]
    assert len(signals) == 1 and signals[0]["confirmed"]
    assert signals[0]["entry_after"] == "2017-11-09"
    assert trouble.calls[0][1]["Idempotency-Key"] == signals[0]["id"]
    assert store.snapshot()["alerts"][0]["state"] == "Queued"
    run_analysis(store, settings, force=True, clock=now, provider=provider)
    assert len([record for record in store.snapshot()["signals"] if record["origin"] == "Forward"]) == 1
    assert len(trouble.calls) == 1
    recovered = Sink(True)
    real_deliver(store,settings,at("2017-11-09T00:00:00"),http=recovered)
    assert recovered.calls[0][1]["Idempotency-Key"] == signals[0]["id"]
    assert store.snapshot()["alerts"][0]["state"] == "Delivered"
    assert licensed_in(dashboard_snapshot(store,settings,now))


def test_locks_prevent_overlapping_checks(app_state):
    store, settings = app_state
    with acquire_run(store.path) as acquired:
        assert acquired
        assert run_analysis(store,settings,force=True,offline=True)["busy"]
    assert not store.snapshot()["runs"]


def test_watchlist_endpoints_add_pause_edit_remove_and_keep_state(app_state):
    store, settings = app_state

    class SchedulerStub:
        def run(self, **kwargs):
            return True

    app = create_app(settings,store,SchedulerStub(),["localhost"])
    client = app.test_client()
    headers = {"X-SignalDesk-Request":"dashboard","Sec-Fetch-Site":"same-origin"}
    assert client.get("/api/health").json == {"ok":True}
    assert client.post("/api/watchlist",json={"symbol":"AAPL"}).status_code == 403
    assert client.post("/api/watchlist",json={"symbol":"AAPL"},
                       headers={**headers,"Sec-Fetch-Site":"cross-site"}).status_code == 403
    assert client.post("/api/watchlist",json={"symbol":"aapl"},headers=headers).status_code == 201
    assert client.post("/api/watchlist",json={"symbol":"AAPL"},headers=headers).status_code == 400
    reply = client.patch("/api/watchlist/AAPL",json={"enabled":False,"interval_minutes":180},headers=headers)
    assert reply.status_code == 200
    assert not reply.json["enabled"] and reply.json["interval_minutes"] == 180
    assert client.delete("/api/watchlist/AAPL",json={},headers=headers).status_code == 200
    assert client.delete("/api/watchlist/AAPL",json={},headers=headers).status_code == 404
    assert client.post("/api/run",json={},headers=headers).status_code == 202
    assert [entry["symbol"] for entry in Store(settings.database).watchlist()] == ["TTWO"]


def test_paused_stock_cannot_enqueue_forward_signal(app_state):
    store, _ = app_state
    store.edit_stock({"symbol":"TTWO","enabled":False,"interval_minutes":60})
    record = {"id":"test","symbol":"TTWO","source_id":"massive","origin":"Forward",
              "session":"2026-12-02","confirmed":True}
    assert store.save_signals([record],webhook_enabled=True) == 0
    assert not store.snapshot()["alerts"]
