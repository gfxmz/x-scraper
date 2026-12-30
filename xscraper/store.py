"""Magazyn danych oparty wylacznie na plikach JSONL (append-only).

Uklad katalogu projektu:
  tweets.jsonl       - unikalne wpisy (jeden rekord na ID)
  provenance.jsonl   - kazde trafienie wpisu: (id, job, via, query) - do raportu pokrycia
  users.jsonl        - obserwacje kont w czasie (max 1 na konto na dzien)
  edges.jsonl        - relacje: reply / quote / retweet / mention
  media.jsonl, links.jsonl
  manifest.jsonl     - dziennik zapytan i okien (metodologia)
  snapshots.jsonl    - ponowne odczyty wpisow po 24h/7d/30d
  raw/YYYY-MM-DD.jsonl.gz - surowe odpowiedzi X
  state.json         - stan wznawiania
"""
from __future__ import annotations

import gzip
import json
import os
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Iterator


def jdefault(o):
    if isinstance(o, (datetime, date)):
        return o.isoformat()
    if isinstance(o, set):
        return sorted(o)
    return str(o)


def dumps(rec) -> str:
    return json.dumps(rec, ensure_ascii=False, default=jdefault)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def iter_jsonl(path: Path) -> Iterator[dict]:
    if not path.exists():
        return
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue  # urwana ostatnia linia po twardym przerwaniu


class Store:
    FILES = ["tweets", "provenance", "users", "edges", "media", "links", "manifest", "snapshots"]

    def __init__(self, root: str | Path, load_index: bool = True):
        self.root = Path(root)
        (self.root / "raw").mkdir(parents=True, exist_ok=True)
        self.state_path = self.root / "state.json"
        self.state = json.loads(self.state_path.read_text(encoding="utf-8")) if self.state_path.exists() else {}
        self.state.setdefault("done", {})
        self._fh: dict = {}
        self.tweet_ids: set[int] = set()
        self.prov_keys: set[tuple] = set()
        self.user_keys: set[tuple] = set()
        self.edge_keys: set[tuple] = set()
        self.media_keys: set[tuple] = set()
        self.link_keys: set[tuple] = set()
        if load_index:
            self._load_index()

    # ------------------------------------------------------------ index
    def _load_index(self):
        for r in self.iter("tweets"):
            self.tweet_ids.add(int(r["id"]))
        for r in self.iter("provenance"):
            self.prov_keys.add((int(r["id"]), r["job"], r["via"]))
        for r in self.iter("users"):
            self.user_keys.add((int(r["id"]), r["_obs_date"]))
        for r in self.iter("edges"):
            self.edge_keys.add((r["type"], r["src_id"], r["dst_id"], r.get("tweet_id")))
        for r in self.iter("media"):
            self.media_keys.add((r["tweet_id"], r["url"]))
        for r in self.iter("links"):
            self.link_keys.add((r["tweet_id"], r["url"]))

    # ------------------------------------------------------------ io
    def path(self, name: str) -> Path:
        return self.root / f"{name}.jsonl"

    def iter(self, name: str) -> Iterator[dict]:
        return iter_jsonl(self.path(name))

    def append(self, name: str, rec: dict):
        fh = self._fh.get(name)
        if fh is None:
            fh = self._fh[name] = open(self.path(name), "a", encoding="utf-8")
        fh.write(dumps(rec) + "\n")
        fh.flush()

    def raw(self, kind: str, meta: dict, payload):
        p = self.root / "raw" / f"{datetime.now(timezone.utc):%Y-%m-%d}.jsonl.gz"
        with gzip.open(p, "at", encoding="utf-8") as f:
            f.write(dumps({"_kind": kind, "_ts": now_iso(), **meta, "payload": payload}) + "\n")

    def close(self):
        for fh in self._fh.values():
            fh.close()
        self._fh.clear()
        self.save_state()

    # ------------------------------------------------------------ dedup add
    def add_tweet(self, rec: dict) -> bool:
        tid = int(rec["id"])
        if tid in self.tweet_ids:
            return False
        self.tweet_ids.add(tid)
        self.append("tweets", rec)
        return True

    def add_provenance(self, tid: int, job: str, via: str, query: str | None):
        k = (int(tid), job, via)
        if k in self.prov_keys:
            return
        self.prov_keys.add(k)
        self.append("provenance", {"id": int(tid), "job": job, "via": via, "query": query, "ts": now_iso()})

    def add_user_obs(self, rec: dict, via: str):
        d = datetime.now(timezone.utc).date().isoformat()
        k = (int(rec["id"]), d)
        if k in self.user_keys:
            return
        self.user_keys.add(k)
        self.append("users", {**rec, "_obs_date": d, "_obs_ts": now_iso(), "_via": via})

    def add_edge(self, rec: dict):
        k = (rec["type"], rec["src_id"], rec["dst_id"], rec.get("tweet_id"))
        if k in self.edge_keys:
            return
        self.edge_keys.add(k)
        self.append("edges", rec)

    def add_media(self, rec: dict):
        k = (rec["tweet_id"], rec["url"])
        if k not in self.media_keys:
            self.media_keys.add(k)
            self.append("media", rec)

    def add_link(self, rec: dict):
        k = (rec["tweet_id"], rec["url"])
        if k not in self.link_keys:
            self.link_keys.add(k)
            self.append("links", rec)

    # ------------------------------------------------------------ state
    def is_done(self, key: str) -> bool:
        return key in self.state["done"]

    def mark_done(self, key: str, info: dict | None = None):
        self.state["done"][key] = info or now_iso()
        self.save_state()

    def save_state(self):
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=2, ensure_ascii=False, default=jdefault), encoding="utf-8")
        os.replace(tmp, self.state_path)

    # ------------------------------------------------------------ helpers
    def latest_users(self) -> dict[int, dict]:
        out: dict[int, dict] = {}
        for r in self.iter("users"):
            out[int(r["id"])] = r
        return out
