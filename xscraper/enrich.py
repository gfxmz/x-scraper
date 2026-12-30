"""Wzbogacanie: snapshoty (zanikanie tresci), linki, media (pHash), Community Notes."""
from __future__ import annotations

import asyncio
import csv
import hashlib
import logging
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .normalize import domain_of
from .pacing import Pacer, check_health
from .store import Store, now_iso

log = logging.getLogger("xscraper.enrich")
UA = {"User-Agent": "Mozilla/5.0 (research link resolver; xscraper)"}


def _parse(ts):
    if not ts:
        return None
    dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _edited(t: dict) -> bool:
    ec = t.get("editControl")
    if not isinstance(ec, dict):
        return False
    ids = ec.get("edit_tweet_ids") or (ec.get("initial_tweet_id") and [ec.get("initial_tweet_id")]) or []
    return len(ids) > 1


# ================================================================ snapshots
async def run_snapshots(cfg: dict, backend, store: Store):
    sc = cfg["snapshots"]
    ages = [int(a) for a in sc["ages_hours"]]
    jobs = set(sc["jobs"]) if sc.get("jobs") else None
    done = {(int(r["id"]), int(r["age_hours"])) for r in store.iter("snapshots")}
    eligible = None
    if jobs:
        eligible = {k[0] for k in store.prov_keys if k[1] in jobs}
    now = datetime.now(timezone.utc)
    due: list[tuple[int, int]] = []
    for t in store.iter("tweets"):
        tid = int(t["id"])
        if eligible is not None and tid not in eligible:
            continue
        base = _parse(t.get("_collected_at"))
        if not base:
            continue
        for a in ages:
            if (tid, a) not in done and now >= base + timedelta(hours=a):
                due.append((tid, a))
                break  # jeden zalegly snapshot na wpis na uruchomienie
    due = due[: int(sc["max_per_run"])]
    log.info("Snapshoty do wykonania: %d", len(due))
    pacer = Pacer(cfg)
    users_checked: dict[int, str] = {}
    due_ids = {tid for tid, _ in due}
    original = {int(t["id"]): t for t in store.iter("tweets") if int(t["id"]) in due_ids} if due else {}
    for i in range(0, len(due), int(sc["batch"])):
        chunk = due[i: i + int(sc["batch"])]
        await check_health(backend, cfg)
        raw, found = await backend.tweets_by_ids([tid for tid, _ in chunk])
        if raw is not None:
            store.raw("snapshot", {"ids": [c[0] for c in chunk]}, raw)
        for tid, age in chunk:
            t = found.get(tid)
            rec = {"id": tid, "age_hours": age, "checked_at": now_iso()}
            if t:
                rec.update(status="available", replyCount=t.get("replyCount"), retweetCount=t.get("retweetCount"),
                           likeCount=t.get("likeCount"), quoteCount=t.get("quoteCount"),
                           viewCount=t.get("viewCount"), bookmarkedCount=t.get("bookmarkedCount"),
                           edited=_edited(t))
            else:
                rec["status"] = "unavailable"
                uid = ((original.get(tid) or {}).get("user") or {}).get("id")
                if uid:
                    if uid not in users_checked:
                        try:
                            u = await backend.user_by_id(int(uid))
                            users_checked[uid] = "active" if u else "missing_or_suspended"
                            if u and u.get("protected"):
                                users_checked[uid] = "protected"
                        except Exception as e:
                            users_checked[uid] = f"error:{e!r}"[:80]
                    rec["user_status"] = users_checked[uid]
            store.append("snapshots", rec)
        await pacer.step()
    store.close()


# ================================================================ links
def _load_lowcred(path: str | None) -> set[str]:
    if not path or not Path(path).exists():
        return set()
    out = set()
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip().lower()
        if line and not line.startswith("#"):
            out.add(line.split(",")[0].removeprefix("www."))
    return out


def resolve_url(url: str, timeout: int) -> tuple[str, int | None]:
    for method in ("HEAD", "GET"):
        try:
            req = urllib.request.Request(url, method=method, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.geturl(), r.status
        except Exception:
            continue
    return url, None


def wayback_save(url: str, timeout: int = 60) -> str | None:
    try:
        req = urllib.request.Request("https://web.archive.org/save/" + url, headers=UA)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.geturl()
    except Exception as e:
        log.debug("Wayback nieudany dla %s: %s", url, e)
        return None


def run_links(cfg: dict, store: Store):
    lc = cfg["links"]
    lowcred = _load_lowcred(lc.get("_lowcred_path"))
    shorteners = set(lc["shorteners"])
    out = store.path("links_resolved")
    done = {r["url"] for r in store.iter("links_resolved")}
    n = 0
    for ln in store.iter("links"):
        url = ln["url"]
        if url in done:
            continue
        done.add(url)
        final, status = url, None
        if lc["resolve"] and (ln.get("domain") in shorteners):
            final, status = resolve_url(url, lc["timeout"])
        dom = domain_of(final)
        rec = {"url": url, "final_url": final, "http_status": status, "domain": dom,
               "lowcred": bool(dom and any(dom == d or dom.endswith("." + d) for d in lowcred)),
               "resolved_at": now_iso()}
        if lc.get("wayback"):
            rec["wayback"] = wayback_save(final)
        store.append("links_resolved", rec)
        n += 1
    store.close()
    log.info("Rozwiazano %d nowych linkow -> %s", n, out)


# ================================================================ media
def run_media(cfg: dict, store: Store):
    try:
        import imagehash
        from PIL import Image
    except ImportError:
        raise SystemExit("Zainstaluj: pip install pillow imagehash")
    mc = cfg["media"]
    folder = store.root / "media_files"
    folder.mkdir(exist_ok=True)
    done = {r["url"] for r in store.iter("media_hashes")}
    for m in store.iter("media"):
        src = m["url"] if m["type"] == "photo" else m.get("thumb")
        if not src or m["url"] in done:
            continue
        if m["type"] != "photo" and "video_thumb" not in mc["types"]:
            continue
        done.add(m["url"])
        name = hashlib.sha1(src.encode()).hexdigest()[:20] + ".jpg"
        p = folder / name
        rec = {"tweet_id": m["tweet_id"], "url": m["url"], "src": src, "file": f"media_files/{name}"}
        try:
            if not p.exists():
                with urllib.request.urlopen(urllib.request.Request(src, headers=UA), timeout=20) as r:
                    p.write_bytes(r.read())
            with Image.open(p) as im:
                rec["phash"] = str(imagehash.phash(im))
                rec["sha256"] = hashlib.sha256(p.read_bytes()).hexdigest()
        except Exception as e:
            rec["error"] = repr(e)[:200]
        store.append("media_hashes", rec)
    store.close()
    # klastry wizualnie podobnych obrazow
    import imagehash
    recs = [r for r in store.iter("media_hashes") if r.get("phash")]
    hashes = [imagehash.hex_to_hash(r["phash"]) for r in recs]
    parent = list(range(len(recs)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i in range(len(recs)):
        for j in range(i + 1, len(recs)):
            if hashes[i] - hashes[j] <= mc["phash_distance"]:
                parent[find(i)] = find(j)
    groups: dict[int, list] = {}
    for i, r in enumerate(recs):
        groups.setdefault(find(i), []).append(r["tweet_id"])
    clusters = [{"cluster": k, "tweet_ids": sorted(set(v)), "size": len(set(v))}
                for k, v in groups.items() if len(set(v)) > 1]
    clusters.sort(key=lambda c: -c["size"])
    p = store.path("media_clusters")
    p.write_text("".join(__import__("json").dumps(c) + "\n" for c in clusters), encoding="utf-8")
    log.info("Obrazy: %d z hashem, %d klastrow powtorzen -> %s", len(recs), len(clusters), p)


# ================================================================ Community Notes
def run_notes(store: Store, notes_tsv: str, status_tsv: str | None = None):
    """Laczy publiczne dane Community Notes (pobierane recznie z
    https://x.com/i/communitynotes/download-data) z wpisami korpusu."""
    ids = store.tweet_ids
    status = {}
    if status_tsv:
        with open(status_tsv, encoding="utf-8") as f:
            for r in csv.DictReader(f, delimiter="\t"):
                status[r["noteId"]] = r.get("currentStatus")
    n = 0
    with open(notes_tsv, encoding="utf-8") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            try:
                tid = int(r["tweetId"])
            except (KeyError, ValueError):
                continue
            if tid in ids:
                store.append("community_notes", {
                    "tweet_id": tid, "note_id": r.get("noteId"), "created_ms": r.get("createdAtMillis"),
                    "classification": r.get("classification"), "summary": r.get("summary"),
                    "current_status": status.get(r.get("noteId"))})
                n += 1
    store.close()
    log.info("Dopasowano %d notatek Community Notes", n)
