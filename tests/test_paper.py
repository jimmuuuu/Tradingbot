from datetime import datetime, timezone
from decimal import Decimal

from signaldesk.paper import queue, settle, view
from signaldesk.storage import Store


def at(hour, minute=0):
    return datetime(2026, 12, 4, hour, minute, tzinfo=timezone.utc)


class QuoteProvider:
    def get(self, path, label, **params):
        assert path == "/v3/quotes/TTWO"
        stamp = params["timestamp.gte"]
        return {"results": [
            {"sip_timestamp": stamp - 1, "bid_price": 5, "ask_price": 6, "bid_size": 1, "ask_size": 1},
            {"sip_timestamp": stamp, "bid_price": 100, "ask_price": 101, "bid_size": 1, "ask_size": 1},
        ]}


def test_paper_round_trip_is_forward_only_and_durable(tmp_path):
    store = Store(tmp_path / "test.sqlite")
    queue(store, "buy1", "TTWO", "buy", at(14))
    queue(store, "buy1", "TTWO", "buy", at(14))
    settle(store, None, at(15))
    settle(store, QuoteProvider(), at(14, 15))
    assert [row["status"] for row in view(store)["orders"]] == ["Queued"]
    settle(store, QuoteProvider(), at(15))
    state = view(Store(store.path))
    fill, = state["orders"]
    assert int(fill["quote_ns"]) == int(at(14, 30).timestamp()) * 10**9
    assert Decimal(fill["price"]) == 101
    assert state["positions"] == {"TTWO": 1}
    queue(store, "sell1", "TTWO", "sell", at(15))
    settle(store, QuoteProvider(), at(16))
    state = view(store)
    assert state["positions"] == {}
    assert Decimal(state["cash"]) == 9999
    queue(store, "sell2", "TTWO", "sell", at(16))
    settle(store, QuoteProvider(), at(17))
    assert view(store)["orders"][0]["status"] == "Rejected"
