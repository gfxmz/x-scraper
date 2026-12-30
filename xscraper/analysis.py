"""Warstwa analityczna (oddzielona od zbierania): tekst, jezyk, wskazniki CIB, tematy.

Wyniki to wskazniki do dalszej weryfikacji jakosciowej, a nie rozstrzygniecia
o nieautentycznosci - zob. docs/METODOLOGIA.md.
"""
from __future__ import annotations

import json
import logging
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from itertools import combinations

from .store import Store, now_iso

log = logging.getLogger("xscraper.analysis")

URL_RE = re.compile(r"https?://\S+")
MENTION_RE = re.compile(r"@\w{1,15}")
HASHTAG_RE = re.compile(r"#(\w+)")
WS_RE = re.compile(r"\s+")


def _emoji(c: str) -> bool:
    o = ord(c)
    return 0x1F300 <= o <= 0x1FAFF or 0x2600 <= o <= 0x27BF or 0x1F1E6 <= o <= 0x1F1FF


def normalize_text(s: str, keep_hashtags: bool = True) -> str:
    s = URL_RE.sub(" <URL> ", s or "")
    s = MENTION_RE.sub(" <USER> ", s)
    s = "".join(" <EMOJI> " if _emoji(c) else c for c in s)
    if not keep_hashtags:
        s = HASHTAG_RE.sub(r"\1", s)
    s = s.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    return WS_RE.sub(" ", s).strip()


def _dt(s):
    d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _write(store: Store, name: str, rows):
    p = store.path(name)
    with open(p, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
    return p


# ================================================================ text + language
def run_text(cfg, store: Store):
    detector = None
    try:
        from lingua import LanguageDetectorBuilder
        detector = LanguageDetectorBuilder.from_all_languages().with_preloaded_language_models().build()
    except ImportError:
        log.warning("Brak pakietu lingua-language-detector - uzywam tylko pola 'lang' z X.")
    rows = []
    for t in store.iter("tweets"):
        if t.get("is_retweet"):
            continue
        norm = normalize_text(t.get("rawContent", ""))
        r = {"id": t["id"], "user_id": (t.get("user") or {}).get("id"), "date": t.get("date"),
             "lang_x": t.get("lang"), "text_norm": norm, "n_tokens": len(norm.split())}
        if detector:
            clean = norm.replace("<URL>", "").replace("<USER>", "").replace("<EMOJI>", "")
            lg = detector.detect_language_of(clean) if len(clean) > 15 else None
            r["lang_detected"] = lg.iso_code_639_1.name.lower() if lg else None
        rows.append(r)
    p = _write(store, "text_features", rows)
    log.info("Tekst: %d wpisow -> %s", len(rows), p)


# ================================================================ CIB
def near_duplicates(cfg, store: Store):
    try:
        from datasketch import MinHash, MinHashLSH
    except ImportError:
        raise SystemExit("Zainstaluj: pip install datasketch")
    a = cfg["analysis"]
    k = int(a["shingle"])
    lsh = MinHashLSH(threshold=float(a["neardup_threshold"]), num_perm=128)
    meta = {}
    for t in store.iter("tweets"):
        if t.get("is_retweet"):
            continue
        toks = normalize_text(t.get("rawContent", "")).lower().split()
        if len(toks) < k + 2:
            continue
        mh = MinHash(num_perm=128)
        for i in range(len(toks) - k + 1):
            mh.update(" ".join(toks[i:i + k]).encode())
        key = str(t["id"])
        lsh.insert(key, mh)
        meta[key] = (mh, (t.get("user") or {}).get("id"), t.get("date"), t.get("rawContent", "")[:280])
    parent = {x: x for x in meta}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for key, (mh, *_r) in meta.items():
        for other in lsh.query(mh):
            if other != key:
                parent[find(key)] = find(other)
    groups = defaultdict(list)
    for key in meta:
        groups[find(key)].append(key)
    out = []
    for g in groups.values():
        users = {meta[x][1] for x in g}
        if len(users) < int(a["neardup_min_accounts"]):
            continue
        dates = sorted(_dt(meta[x][2]) for x in g)
        out.append({"size": len(g), "n_accounts": len(users), "first": dates[0].isoformat(),
                    "last": dates[-1].isoformat(), "span_minutes": (dates[-1] - dates[0]).total_seconds() / 60,
                    "example": meta[g[0]][3], "tweet_ids": sorted(int(x) for x in g),
                    "user_ids": sorted(u for u in users if u is not None)})
    out.sort(key=lambda r: (-r["n_accounts"], r["span_minutes"]))
    return _write(store, "cib_neardup", out), len(out)


def co_retweets(cfg, store: Store):
    a = cfg["analysis"]
    window = float(a["coretweet_seconds"])
    by_orig = defaultdict(list)
    for t in store.iter("tweets"):
        if t.get("is_retweet") and t.get("retweetedTweetId"):
            by_orig[t["retweetedTweetId"]].append((_dt(t["date"]), (t.get("user") or {}).get("id")))
    pairs = Counter()
    for orig, rts in by_orig.items():
        rts.sort()
        for i in range(len(rts)):
            j = i + 1
            while j < len(rts) and (rts[j][0] - rts[i][0]).total_seconds() <= window:
                u, v = sorted((rts[i][1], rts[j][1]), key=str)
                if u != v:
                    pairs[(u, v)] += 1
                j += 1
    rows = [{"user_a": u, "user_b": v, "co_retweets": n, "window_s": window}
            for (u, v), n in pairs.most_common() if n >= int(a["coretweet_min_count"])]
    return _write(store, "cib_coretweet", rows), len(rows)


def synchrony(cfg, store: Store):
    a = cfg["analysis"]
    b = int(a["sync_bucket_seconds"])
    buckets = defaultdict(set)
    for t in store.iter("tweets"):
        uid = (t.get("user") or {}).get("id")
        if uid is not None and t.get("date"):
            buckets[uid].add(int(_dt(t["date"]).timestamp()) // b)
    users = [u for u, s in buckets.items() if len(s) >= int(a["sync_min_posts"])]
    users = sorted(users, key=lambda u: -len(buckets[u]))[: int(a["sync_max_users"])]
    rows = []
    for u, v in combinations(users, 2):
        A, B = buckets[u], buckets[v]
        inter = len(A & B)
        if not inter:
            continue
        j = inter / len(A | B)
        if j >= float(a["sync_threshold"]):
            rows.append({"user_a": u, "user_b": v, "jaccard": round(j, 3), "shared_buckets": inter,
                         "bucket_s": b})
    rows.sort(key=lambda r: -r["jaccard"])
    return _write(store, "cib_synchrony", rows), len(rows)


def creation_clusters(cfg, store: Store):
    a = cfg["analysis"]
    by_day = defaultdict(list)
    for uid, u in store.latest_users().items():
        if u.get("created"):
            by_day[str(u["created"])[:10]].append({"id": uid, "username": u.get("username"),
                                                    "followers": u.get("followersCount"),
                                                    "statuses": u.get("statusesCount")})
    rows = [{"created_date": d, "n_accounts": len(v), "accounts": v}
            for d, v in by_day.items() if len(v) >= int(a["creation_min_accounts"])]
    rows.sort(key=lambda r: -r["n_accounts"])
    return _write(store, "cib_creation", rows), len(rows)


def run_cib(cfg, store: Store):
    res = {}
    for name, fn in [("neardup", near_duplicates), ("coretweet", co_retweets),
                     ("synchrony", synchrony), ("creation", creation_clusters)]:
        try:
            p, n = fn(cfg, store)
            res[name] = n
            log.info("CIB %s: %d -> %s", name, n, p)
        except SystemExit as e:
            log.warning("%s pominiete: %s", name, e)
    lines = ["# Wskazniki skoordynowanych zachowan (CIB)", "", f"Wygenerowano: {now_iso()}", "",
             "| Wskaznik | Liczba trafien | Plik |", "|---|---|---|"]
    for k, v in res.items():
        lines.append(f"| {k} | {v} | cib_{k}.jsonl |")
    lines += ["", "Uwaga: wskazniki wymagaja weryfikacji jakosciowej. Wspolny czas publikacji, "
              "identyczny tekst czy wspolna data zalozenia konta maja niewinne wyjasnienia "
              "(harmonogramy redakcji, kampanie oficjalne, boty informacyjne)."]
    (store.root / "cib_summary.md").write_text("\n".join(lines), encoding="utf-8")


# ================================================================ topics
def run_topics(cfg, store: Store):
    try:
        import numpy as np
        from sentence_transformers import SentenceTransformer
    except ImportError:
        raise SystemExit("Zainstaluj: pip install sentence-transformers numpy")
    a = cfg["analysis"]
    docs, ids = [], []
    for t in store.iter("tweets"):
        if t.get("is_retweet"):
            continue
        txt = normalize_text(t.get("rawContent", "")).replace("<URL>", "").replace("<USER>", "").replace("<EMOJI>", "")
        if len(txt.split()) >= 4:
            docs.append(txt)
            ids.append(int(t["id"]))
    model_name = a["embedding_model"]
    model = SentenceTransformer(model_name)
    prefix = "passage: " if "e5" in model_name else ""
    emb = model.encode([prefix + d for d in docs], batch_size=64, show_progress_bar=True, normalize_embeddings=True)
    np.save(store.root / "embeddings.npy", emb)
    _write(store, "embeddings_index", [{"row": i, "id": tid} for i, tid in enumerate(ids)])
    (store.root / "embeddings_meta.json").write_text(json.dumps(
        {"model": model_name, "prefix": prefix, "n": len(ids), "created": now_iso()}, indent=2), encoding="utf-8")
    try:
        from bertopic import BERTopic
    except ImportError:
        log.warning("Brak bertopic - zapisano tylko embeddingi.")
        return
    tm = BERTopic(min_topic_size=int(a["min_topic_size"]), language="multilingual", calculate_probabilities=False)
    topics, _ = tm.fit_transform(docs, emb)
    _write(store, "topics", [{"id": tid, "topic": int(tp)} for tid, tp in zip(ids, topics)])
    info = tm.get_topic_info()
    info.to_csv(store.root / "topics_info.csv", index=False, encoding="utf-8-sig")
    tm.save(str(store.root / "bertopic_model"), serialization="safetensors", save_ctfidf=True)
    log.info("Tematy: %d -> topics.jsonl, topics_info.csv", len(info) - 1)
