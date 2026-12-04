"""SignalDesk command-line entry points."""
import argparse
from dataclasses import replace
import json
import logging
from pathlib import Path
import shutil

from .config import DEFAULT_WATCHLIST, ROOT, Settings, load_watchlist
from .storage import Store, pack
from .market import now_utc
from . import paper
from .web import serve
from .worker import dashboard_snapshot, run_analysis


def write_json(destination, value):
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp")
    temporary.write_text(pack(value) + "\n", encoding="utf-8")
    temporary.replace(destination)


def licensed_in(snapshot):
    if any(order["status"] == "Filled" for order in snapshot.get("paper", {}).get("orders", [])):
        return True
    return any(signal["source_id"] == "massive" for signal in snapshot["signals"]) or any(
        (asset.get("prices") or {}).get("source_id") == "massive"
        or any(name.startswith(("Company news", "Industry peer news", "Structured company guidance",
                               "Analyst and earnings data"))
               for name in asset.get("research", {}).get("sources", {}))
        for asset in snapshot["assets"].values()
    )


def main():
    parser = argparse.ArgumentParser(description="SignalDesk stock research")
    parser.add_argument("--db", type=Path, help="Path to a SQLite database.")
    parser.add_argument("--watchlist", type=Path, default=DEFAULT_WATCHLIST)
    commands = parser.add_subparsers(dest="command", required=True)
    analyze = commands.add_parser("analyze", help="Run due checks and evaluate prior patterns.")
    analyze.add_argument("--paper-side", choices=("buy", "sell"))
    analyze.add_argument("--paper-symbol", default="TTWO")
    analyze.add_argument("--paper-id")
    analyze.add_argument("--force", action="store_true")
    analyze.add_argument("--offline", action="store_true", help="Use only bundled CC0 prices.")
    analyze.add_argument("--sync-config", action="store_true", help="Apply the repo watchlist to persistent state.")
    analyze.add_argument("--snapshot", type=Path)
    analyze.add_argument("--backup", type=Path)
    snapshot_command = commands.add_parser("snapshot", help="Export the current dashboard state.")
    snapshot_command.add_argument("output", type=Path)
    web = commands.add_parser("serve", help="Run the personal dashboard and scheduler.")
    web.add_argument("--host", default="127.0.0.1")
    web.add_argument("--port", type=int, default=3000)
    web.add_argument("--allowed-host", action="append", default=[])
    site = commands.add_parser("build-pages", help="Build the static GitHub Pages dashboard.")
    site.add_argument("--snapshot", type=Path, required=True)
    site.add_argument("--output", type=Path, default=Path("dist"))
    site.add_argument("--repository", required=True)
    site.add_argument("--branch", default="main")
    site.add_argument("--private-state", action="store_true")

    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.command == "build-pages":
        snapshot = json.loads(args.snapshot.read_text(encoding="utf-8"))
        if licensed_in(snapshot):
            parser.error("The snapshot contains licensed sources. Build with an archive-only state.")
        args.output.mkdir(parents=True, exist_ok=True)
        shutil.copytree(ROOT / "dashboard", args.output, dirs_exist_ok=True)
        write_json(args.output / "snapshot.json", snapshot)
        write_json(args.output / "deployment.json", {"repository": args.repository, "branch": args.branch,
                                                         "public_state": not args.private_state})
        (args.output / ".nojekyll").touch()
        return 0

    settings = Settings.from_env(args.db)
    entries = load_watchlist(args.watchlist)
    if args.command == "serve":
        hosts = ["localhost", "127.0.0.1", "[::1]", *args.allowed_host]
        serve(settings, args.host, args.port, hosts, args.watchlist)
        return 0

    if args.command == "analyze" and args.offline:
        settings = replace(settings, massive_key="", webhook_url="", webhook_token="")
    store = Store(settings.database, entries)
    if args.command == "snapshot":
        write_json(args.output, dashboard_snapshot(store, settings))
        return 0

    if args.sync_config:
        store.write_watchlist(entries)
    if args.paper_side:
        if args.offline or not args.paper_id:
            parser.error("Paper orders require a unique ID and online mode.")
        try:
            paper.queue(store, args.paper_id, args.paper_symbol, args.paper_side, now_utc())
        except ValueError as error:
            parser.error(str(error))
    result = run_analysis(store, settings, force=args.force, offline=args.offline)
    if args.snapshot:
        write_json(args.snapshot, dashboard_snapshot(store, settings))
    if args.backup:
        store.backup(args.backup)
    print(pack(result))
    return 2 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
