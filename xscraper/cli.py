"""Command-line interface: python -m xscraper <command> -c project.yaml"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from pathlib import Path

from . import config as C
from .store import Store

log = logging.getLogger("xscraper")


def setup_logging(root: Path, verbose: bool):
    root.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=[logging.StreamHandler(sys.stdout),
                                  logging.FileHandler(root / "xscraper.log", encoding="utf-8")])
    try:
        from twscrape.logger import set_log_level
        set_log_level("DEBUG" if verbose else "INFO")
    except ImportError:
        pass


class Lock:
    """Prevents concurrent runs (e.g. from Task Scheduler / cron)."""

    def __init__(self, root: Path):
        self.p = root / ".lock"

    def __enter__(self):
        if self.p.exists():
            try:
                pid = int(self.p.read_text())
                os.kill(pid, 0)
                raise SystemExit(f"Another x-scraper process (PID {pid}) is working on this project.")
            except (OSError, ValueError):
                pass  # dead process - take over the lock
        self.p.write_text(str(os.getpid()))
        return self

    def __exit__(self, *a):
        self.p.unlink(missing_ok=True)


def main(argv=None):
    p = argparse.ArgumentParser(prog="x-scraper", description="Research-grade X data collection to JSONL files")
    p.add_argument("-c", "--config", default="project.yaml")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add-account", help="add an X account from cookies")
    a.add_argument("--username", required=True)
    a.add_argument("--cookies", required=True, help='"auth_token=...; ct0=..."')
    a.add_argument("--proxy")
    sub.add_parser("health", help="account pool status")

    r = sub.add_parser("run", help="run the jobs defined in YAML")
    r.add_argument("--job", action="append", help="only selected jobs (repeatable)")
    r.add_argument("--no-context", action="store_true", help="skip replies/quotes/retweeters")

    sub.add_parser("snapshot", help="re-read posts (24h/7d/30d)")
    sub.add_parser("links", help="expand short links, domains, low-credibility list, Wayback")
    sub.add_parser("media", help="download images + perceptual hash + repetition clusters")
    n = sub.add_parser("notes", help="join Community Notes from the public TSV dump")
    n.add_argument("notes_tsv")
    n.add_argument("--status-tsv")

    an = sub.add_parser("analyze", help="analyses: text | cib | topics | all")
    an.add_argument("what", choices=["text", "cib", "topics", "all"])
    nw = sub.add_parser("network", help="export networks to GEXF/GraphML")
    nw.add_argument("--pseudonymize", action="store_true")
    sub.add_parser("coverage", help="coverage report and gap chart")
    sub.add_parser("snowball", help="suggest related hashtags")

    e = sub.add_parser("export", help="export CSV and indented JSON")
    e.add_argument("--pseudonymize", action="store_true")
    e.add_argument("--format", default="csv,json")
    sub.add_parser("dehydrate", help="list of IDs for sharing")
    f = sub.add_parser("freeze", help="freeze a dataset version with SHA-256 checksums")
    f.add_argument("--label")
    pr = sub.add_parser("purge-raw", help="delete raw responses older than the retention period")
    pr.add_argument("--days", type=int)
    sub.add_parser("config", help="show the effective configuration")

    args = p.parse_args(argv)
    cfg = C.load(args.config)
    root = Path(cfg["_data_dir"])
    setup_logging(root, args.verbose)

    if args.cmd == "config":
        return print(C.dump_effective(cfg))

    if args.cmd == "add-account":
        from twscrape import API
        api = API(cfg["_accounts_db"])
        asyncio.run(api.pool.add_account(args.username, "x", "x@example.com", "x",
                                         cookies=args.cookies, proxy=args.proxy or cfg.get("proxy")))
        return print(f"Account {args.username} added.")

    if args.cmd == "health":
        from .backends import make_backend
        h = asyncio.run(make_backend(cfg).health())
        return print(json.dumps(h, indent=2, ensure_ascii=False))

    needs_backend = args.cmd in ("run", "snapshot")
    with Lock(root):
        store = Store(root)
        if needs_backend:
            from .backends import make_backend
            backend = make_backend(cfg)
        if args.cmd == "run":
            from .collector import Collector
            asyncio.run(Collector(cfg, backend, store).run(only=args.job, context=not args.no_context))
        elif args.cmd == "snapshot":
            from .enrich import run_snapshots
            asyncio.run(run_snapshots(cfg, backend, store))
        elif args.cmd == "links":
            from .enrich import run_links
            run_links(cfg, store)
        elif args.cmd == "media":
            from .enrich import run_media
            run_media(cfg, store)
        elif args.cmd == "notes":
            from .enrich import run_notes
            run_notes(store, args.notes_tsv, args.status_tsv)
        elif args.cmd == "analyze":
            from . import analysis as A
            if args.what in ("text", "all"):
                A.run_text(cfg, store)
            if args.what in ("cib", "all"):
                A.run_cib(cfg, store)
            if args.what in ("topics", "all"):
                A.run_topics(cfg, store)
        else:
            from . import reports as R
            if args.cmd == "network":
                R.network(cfg, store, args.pseudonymize)
            elif args.cmd == "coverage":
                R.coverage(cfg, store)
            elif args.cmd == "snowball":
                R.run_snowball(cfg, store)
            elif args.cmd == "export":
                R.export(cfg, store, args.pseudonymize, args.format.split(","))
            elif args.cmd == "dehydrate":
                R.dehydrate(store)
            elif args.cmd == "freeze":
                R.freeze(cfg, store, args.label)
            elif args.cmd == "purge-raw":
                R.purge_raw(cfg, store, args.days)
        store.close()


if __name__ == "__main__":
    main()
