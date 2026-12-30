"""Raport pokrycia, wykres luk, eksport sieci, eksport danych, pseudonimizacja,
dehydratacja, zamrazanie wersji i retencja surowych danych."""
from __future__ import annotations

import csv
import hashlib
import hmac
import json
import logging
import os
import re
import shutil
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import __version__
from .config import dump_effective
from .queries import snowball
from .store import Store, now_iso

log = logging.getLogger("xscraper.reports")


# ================================================================ coverage
def coverage(cfg, store: Store, plot: bool = True):
    prov = defaultdict(set)          # (job, via) -> ids
    for r in store.iter("provenance"):
        prov[(r["job"], r["via"])].add(int(r["id"]))
    wins = [r for r in store.iter("manifest") if r.get("event") == "window"]
    errors = [r for r in store.iter("manifest") if r.get("event") == "error"]
    lines = [f"# Raport pokrycia - {cfg['project']['name']}", "", f"Wygenerowano: {now_iso()}  ",
             f"Wpisy unikalne: {len(store.tweet_ids)}  ", f"Bledy w manifeście: {len(errors)}", ""]
    for job in {j for j, _ in prov}:
        vias = sorted(v for j, v in prov if j == job)
        lines += [f"## Zadanie `{job}`", "", "| Strategia | Wpisy | Unikalne tylko w tej strategii |", "|---|---|---|"]
        for v in vias:
            others = set().union(*(prov[(job, o)] for o in vias if o != v)) if len(vias) > 1 else set()
            lines.append(f"| {v} | {len(prov[(job, v)])} | {len(prov[(job, v)] - others)} |")
        main = [v for v in vias if "embedded" not in v and not v.startswith("context")]
        if len(main) > 1:
            lines += ["", "Nakladanie sie strategii glownych (Jaccard):", ""]
            for i, a in enumerate(main):
                for b in main[i + 1:]:
                    A, B = prov[(job, a)], prov[(job, b)]
                    lines.append(f"- {a} vs {b}: wspolne {len(A & B)}, Jaccard {len(A & B) / max(1, len(A | B)):.2f}")
        jw = [w for w in wins if w["job"] == job]
        st = Counter(w["status"] for w in jw)
        empty = [w for w in jw if w["fetched"] == 0]
        lines += ["", f"Okna: {len(jw)} (ok {st['ok']}, podzielone {st['split']}, "
                  f"nasycone przy minimalnym rozmiarze {st['saturated']}, puste {len(empty)})", ""]
        if st["saturated"]:
            lines.append("**Uwaga:** okna nasycone mogly utracic dane - zmniejsz `min_window_minutes` lub zwieksz `window_cap`.")
        lines.append("")
    if errors:
        lines += ["## Ostatnie bledy", ""] + [f"- {e['ts']} {e.get('label')}: {e.get('error')[:160]}" for e in errors[-15:]]
    p = store.root / "coverage_report.md"
    p.write_text("\n".join(lines), encoding="utf-8")
    log.info("Raport -> %s", p)
    if plot:
        _plot(cfg, store, wins)


def _plot(cfg, store: Store, wins):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        log.warning("Brak matplotlib - pomijam wykres")
        return
    plt.rcParams["font.family"] = "Arial"
    by_job = defaultdict(Counter)
    first_job = {}
    for r in store.iter("provenance"):
        first_job.setdefault(int(r["id"]), r["job"])
    for t in store.iter("tweets"):
        j = first_job.get(int(t["id"]))
        if j and t.get("date"):
            by_job[j][t["date"][:10]] += 1
    jobs = sorted(by_job)
    if not jobs:
        return
    fig, axes = plt.subplots(len(jobs), 1, figsize=(11, 2.6 * len(jobs)), squeeze=False)
    grays = ["0.15", "0.45"]
    for ax, job in zip(axes[:, 0], jobs):
        days = sorted(by_job[job])
        xs = [datetime.fromisoformat(d) for d in days]
        ax.bar(xs, [by_job[job][d] for d in days], width=0.9, color=grays[0])
        for w in (w for w in wins if w["job"] == job):
            x = datetime.fromisoformat(w["window_start"]).replace(tzinfo=None)
            if w["fetched"] == 0:
                ax.axvline(x, color="0.75", lw=0.6, zorder=0)
            elif w["status"] == "saturated":
                ax.axvline(x, color="0.0", lw=1.2, ls="--")
        ax.set_title(f"{job}: wpisy dziennie (jasne linie: puste okna, przerywane: okna nasycone)", fontsize=9)
        ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    out = store.root / "coverage_timeline.png"
    fig.savefig(out, dpi=200)
    log.info("Wykres -> %s", out)


# ================================================================ snowball
def run_snowball(cfg, store: Store):
    for job in cfg["jobs"]:
        if job["type"] != "hashtag":
            continue
        ids = {k[0] for k in store.prov_keys if k[1] == job["name"]}
        tw = (t for t in store.iter("tweets") if int(t["id"]) in ids)
        cand = snowball(tw, list(job.get("tags") or []) + list(job.get("related") or []))
        p = store.root / f"snowball_{job['name']}.json"
        p.write_text(json.dumps({"job": job["name"], "generated": now_iso(),
                                 "instruction": "Zatwierdzone hashtagi dopisz recznie do 'related' w YAML.",
                                 "candidates": cand}, indent=2, ensure_ascii=False), encoding="utf-8")
        log.info("Snowball %s: %d kandydatow -> %s", job["name"], len(cand), p)


# ================================================================ pseudonymization
class Pseudonymizer:
    def __init__(self, cfg, users: dict[int, dict], enabled: bool):
        self.enabled = enabled
        pub = {p.lower().lstrip("@") for p in cfg["privacy"]["public_accounts"]}
        self.public_ids = {uid for uid, u in users.items() if (u.get("username") or "").lower() in pub}
        self.public_names = pub
        salt = os.environ.get(cfg["privacy"]["salt_env"]) if enabled else ""
        if enabled and not salt:
            raise SystemExit(f"Ustaw tajna sol w zmiennej srodowiskowej {cfg['privacy']['salt_env']} "
                             "(np. $env:XC_SALT = '<losowy ciag>'). Przechowuj ja oddzielnie od danych.")
        self.salt = (salt or "").encode()

    def h(self, x) -> str:
        return "u_" + hmac.new(self.salt, str(x).encode(), hashlib.sha256).hexdigest()[:16]

    def uid(self, uid):
        if not self.enabled or uid is None or uid in self.public_ids:
            return uid
        return self.h(uid)

    def name(self, uid, name):
        if not self.enabled or name is None or uid in self.public_ids or name.lower() in self.public_names:
            return name
        return self.h(uid if uid is not None else name)

    def text(self, s):
        if not self.enabled or not s:
            return s
        return re.sub(r"@(\w{1,15})", lambda m: m.group(0) if m.group(1).lower() in self.public_names
                      else "@" + self.h(m.group(1).lower()), s)


# ================================================================ export
def export(cfg, store: Store, pseudonymize: bool, fmt: list[str]):
    users = store.latest_users()
    ps = Pseudonymizer(cfg, users, pseudonymize)
    lr = {r["url"]: r for r in store.iter("links_resolved")}
    notes = Counter(r["tweet_id"] for r in store.iter("community_notes"))
    last_snap = {}
    for r in store.iter("snapshots"):
        last_snap[int(r["id"])] = r
    first_job = {}
    for r in store.iter("provenance"):
        first_job.setdefault(int(r["id"]), r["job"])
    links_by = defaultdict(list)
    for ln in store.iter("links"):
        links_by[ln["tweet_id"]].append(lr.get(ln["url"], {}).get("final_url", ln["url"]))
    rows, full = [], []
    for t in sorted(store.iter("tweets"), key=lambda r: r.get("date") or ""):
        u = t.get("user") or {}
        uid = u.get("id")
        uo = users.get(uid, {})
        tid = int(t["id"])
        snap = last_snap.get(tid, {})
        row = {
            "id": str(tid), "date": t.get("date"), "job": first_job.get(tid), "via": t.get("_first_via"),
            "user_id": ps.uid(uid), "username": ps.name(uid, u.get("username")),
            "user_created": uo.get("created"), "user_followers": uo.get("followersCount"),
            "user_statuses": uo.get("statusesCount"), "user_verified": uo.get("verified"), "user_blue": uo.get("blue"),
            "lang": t.get("lang"), "text": ps.text(t.get("rawContent")),
            "replies": t.get("replyCount"), "retweets": t.get("retweetCount"), "likes": t.get("likeCount"),
            "quotes": t.get("quoteCount"), "views": t.get("viewCount"), "bookmarks": t.get("bookmarkedCount"),
            "hashtags": " ".join(t.get("hashtags") or []),
            "mentions": " ".join(ps.name(m.get("id"), m.get("username")) or "" for m in (t.get("mentionedUsers") or [])),
            "links": " ".join(links_by.get(tid, [])),
            "is_retweet": t.get("is_retweet"), "retweeted_id": t.get("retweetedTweetId"),
            "quoted_id": t.get("quotedTweetId"), "reply_to_id": t.get("inReplyToTweetId"),
            "reply_to_user": ps.uid((t.get("inReplyToUser") or {}).get("id")),
            "conversation_id": t.get("conversationId"), "media_count": t.get("media_count"),
            "source": t.get("sourceLabel"), "community_notes": notes.get(tid, 0),
            "last_snapshot_status": snap.get("status"), "last_snapshot_age_h": snap.get("age_hours"),
            "url": None if pseudonymize and uid not in ps.public_ids else t.get("url"),
        }
        rows.append(row)
        if "json" in fmt:
            rec = dict(t)
            if pseudonymize:
                rec["user"] = {"id": row["user_id"], "username": row["username"]}
                rec["rawContent"] = row["text"]
                rec["mentionedUsers"] = [{"id": ps.uid(m.get("id")), "username": ps.name(m.get("id"), m.get("username"))}
                                         for m in (t.get("mentionedUsers") or [])]
                rec.pop("inReplyToUser", None)
                rec["url"] = row["url"]
            full.append(rec)
    outdir = store.root / ("export_pseudo" if pseudonymize else "export")
    outdir.mkdir(exist_ok=True)
    if "csv" in fmt:
        with open(outdir / "tweets.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["id"])
            w.writeheader()
            w.writerows(rows)
    if "json" in fmt:
        (outdir / "tweets.json").write_text(json.dumps(full, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    log.info("Eksport %d wpisow -> %s", len(rows), outdir)


# ================================================================ network
def network(cfg, store: Store, pseudonymize: bool):
    try:
        import networkx as nx
    except ImportError:
        raise SystemExit("Zainstaluj: pip install networkx")
    users = store.latest_users()
    ps = Pseudonymizer(cfg, users, pseudonymize)
    agg = defaultdict(Counter)
    for e in store.iter("edges"):
        agg[e["type"]][(e["src_id"], e["dst_id"])] += 1
    outdir = store.root / "networks"
    outdir.mkdir(exist_ok=True)

    def node_attrs(uid):
        u = users.get(uid, {})
        return {"label": ps.name(uid, u.get("username")) or str(ps.uid(uid)),
                "followers": int(u.get("followersCount") or 0), "statuses": int(u.get("statusesCount") or 0),
                "created": str(u.get("created") or ""), "verified": bool(u.get("verified")),
                "blue": bool(u.get("blue")), "in_corpus": uid in users}
    allg = nx.DiGraph()
    for typ, edges in agg.items():
        g = nx.DiGraph()
        for (s, d), w in edges.items():
            for n in (s, d):
                nid = str(ps.uid(n))
                if nid not in g:
                    g.add_node(nid, **node_attrs(n))
                if nid not in allg:
                    allg.add_node(nid, **node_attrs(n))
            g.add_edge(str(ps.uid(s)), str(ps.uid(d)), weight=w)
            prev = allg.get_edge_data(str(ps.uid(s)), str(ps.uid(d)), {}).get("weight", 0)
            allg.add_edge(str(ps.uid(s)), str(ps.uid(d)), weight=prev + w)
        nx.write_gexf(g, outdir / f"{typ}.gexf")
        nx.write_graphml(g, outdir / f"{typ}.graphml")
        log.info("Siec %s: %d wezlow, %d krawedzi", typ, g.number_of_nodes(), g.number_of_edges())
    nx.write_gexf(allg, outdir / "all.gexf")
    nx.write_graphml(allg, outdir / "all.graphml")


# ================================================================ sharing / versioning
def dehydrate(store: Store):
    p = store.root / "tweet_ids.txt"
    p.write_text("\n".join(str(i) for i in sorted(store.tweet_ids)) + "\n", encoding="utf-8")
    log.info("Dehydratacja: %d ID -> %s (tylko ten plik udostepniaj publicznie)", len(store.tweet_ids), p)


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def freeze(cfg, store: Store, label: str | None):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = store.root / "frozen" / (f"{stamp}_{label}" if label else stamp)
    dest.mkdir(parents=True)
    for p in sorted(store.root.glob("*.jsonl")):
        shutil.copy2(p, dest / p.name)
    (dest / "config_effective.json").write_text(dump_effective(cfg), encoding="utf-8")
    shutil.copy2(cfg["_config_path"], dest / Path(cfg["_config_path"]).name)
    sums = [f"{sha256(p)}  {p.name}" for p in sorted(dest.iterdir()) if p.is_file()]
    (dest / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8")
    (dest / "FREEZE.json").write_text(json.dumps({
        "frozen_at": now_iso(), "label": label, "xscraper": __version__, "n_tweets": len(store.tweet_ids),
        "config_sha256": cfg["_config_sha256"]}, indent=2), encoding="utf-8")
    log.info("Zamrozono wersje -> %s", dest)


def purge_raw(cfg, store: Store, days: int | None):
    days = days if days is not None else int(cfg["privacy"]["raw_retention_days"])
    limit = datetime.now(timezone.utc).date() - timedelta(days=days)
    n = 0
    for p in (store.root / "raw").glob("*.jsonl.gz"):
        try:
            d = datetime.strptime(p.name[:10], "%Y-%m-%d").date()
        except ValueError:
            continue
        if d < limit:
            p.unlink()
            n += 1
    store.append("manifest", {"event": "purge_raw", "ts": now_iso(), "older_than_days": days, "files_removed": n})
    store.close()
    log.info("Usunieto %d plikow surowych starszych niz %d dni", n, days)
