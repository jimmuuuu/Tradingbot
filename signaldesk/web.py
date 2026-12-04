"""Single-user server for the dashboard and local watchlist controls."""
from dataclasses import replace
import logging
import threading

from flask import Flask, abort, jsonify, request, send_from_directory

from .config import DEFAULT_WATCHLIST, ROOT, load_watchlist, normalize_symbol, watch_entry
from .market import now_utc
from .storage import Store
from .worker import dashboard_snapshot, run_analysis, selected_entries

DASHBOARD = ROOT / "dashboard"
LOG = logging.getLogger(__name__)


class Scheduler:
    def __init__(self, store, settings):
        self.store, self.settings = store, settings
        self.lock = threading.Lock()

    def run(self, force=False, symbol=None):
        if not self.lock.acquire(blocking=False):
            return False

        def work():
            try:
                run_analysis(self.store, self.settings, force=force, symbol=symbol)
            except Exception as error:
                LOG.error("Background analysis failed (%s).", type(error).__name__)
            finally:
                self.lock.release()

        threading.Thread(target=work, name="market-check", daemon=True).start()
        return True

    def start(self):
        stop = threading.Event()

        def tick():
            while not stop.is_set():
                if selected_entries(self.store.watchlist(), now_utc(), False) or (
                    self.settings.webhook_url and self.store.due_alerts(now_utc())
                ):
                    self.run()
                stop.wait(30)

        threading.Thread(target=tick, name="scheduler", daemon=True).start()
        return stop


def create_app(settings, store=None, scheduler=None, allowed_hosts=None):
    app = Flask(__name__, static_folder=None)
    app.config.update(MAX_CONTENT_LENGTH=4096, TRUSTED_HOSTS=allowed_hosts)
    store = store or Store(settings.database, load_watchlist(DEFAULT_WATCHLIST))
    scheduler = scheduler or Scheduler(store, settings)

    @app.after_request
    def headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; "
            "img-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'"
        )
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.before_request
    def mutation_guard():
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            site = request.headers.get("Sec-Fetch-Site")
            if site not in {None, "same-origin", "none"}:
                abort(403)
            if request.headers.get("X-SignalDesk-Request") != "dashboard" or not request.is_json:
                abort(403)

    @app.errorhandler(ValueError)
    def bad_input(error):
        return jsonify(error=str(error)), 400

    @app.errorhandler(403)
    def forbidden(_):
        return jsonify(error="The dashboard request could not be authorized."), 403

    @app.errorhandler(404)
    def not_found(_):
        return jsonify(error="The requested ticker or page was unavailable."), 404

    @app.get("/")
    def index():
        return send_from_directory(DASHBOARD, "index.html")

    @app.get("/assets/<path:filename>")
    def assets(filename):
        return send_from_directory(DASHBOARD / "assets", filename)

    @app.get("/api/health")
    def health():
        return jsonify(ok=True)

    @app.get("/api/state")
    def state():
        return jsonify(dashboard_snapshot(store, settings))

    @app.post("/api/watchlist")
    def add():
        entry = watch_entry(request.get_json())
        store.add_stock(entry)
        store.log("Info", "Added to the watchlist.", entry["symbol"])
        if entry["enabled"]:
            scheduler.run(symbol=entry["symbol"])
        return jsonify(entry), 201

    @app.patch("/api/watchlist/<symbol>")
    def edit(symbol):
        symbol = normalize_symbol(symbol)
        body = request.get_json()
        if not isinstance(body, dict):
            raise ValueError("Provide the monitoring settings.")
        entry = watch_entry({**body, "symbol": symbol})
        if not store.edit_stock(entry):
            abort(404)
        store.log("Info", "Updated monitoring settings.", symbol)
        if entry["enabled"]:
            scheduler.run(symbol=symbol)
        return jsonify(entry)

    @app.delete("/api/watchlist/<symbol>")
    def remove(symbol):
        symbol = normalize_symbol(symbol)
        if not store.remove_stock(symbol):
            abort(404)
        store.log("Info", "Removed from the watchlist. Existing research was retained.", symbol)
        return jsonify(ok=True)

    @app.post("/api/run")
    def refresh():
        busy = not scheduler.run(force=True)
        return jsonify(accepted=not busy, busy=busy), 202

    return app


def serve(settings, host, port, allowed_hosts, watchlist):
    from waitress import serve as run_server

    settings = replace(settings, scheduler="local")
    store = Store(settings.database, load_watchlist(watchlist))
    scheduler = Scheduler(store, settings)
    app = create_app(settings, store, scheduler, allowed_hosts)
    scheduler.start()
    run_server(app, host=host, port=port, threads=6, clear_untrusted_proxy_headers=True)
