"""Testy offline (bez sieci). Uruchom: python -m pytest -q"""
import asyncio
import gzip
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from xscraper import config as C
from xscraper.analysis import normalize_text
from xscraper.backends import Backend
from xscraper.collector import Collector
from xscraper.normalize import split_tweet
from xscraper.queries import job_queries, tag_variants
from xscraper.reports import Pseudonymizer, coverage, export
from xscraper.store import Store

FIX = Path(__file__).parent / "fixtures"


def mk_tweet(i, dt, uid=1, uname="a", text="tekst", **kw):
    return {"id": i, "date": dt, "user": {"id": uid, "username": uname, "displayname": uname,
                                         "created": datetime(2020, 1, 1, tzinfo=timezone.utc), "followersCount": 5},
            "rawContent": text, "lang": "pl", "hashtags": kw.get("hashtags", []),
            "mentionedUsers": kw.get("mentions", []), "links": kw.get("links", []),
            "media": {"photos": [], "videos": [], "animated": []},
            "retweetedTweet": kw.get("rt"), "quotedTweet": None, "inReplyToUser": None,
            "replyCount": 0, "retweetCount": 0, "quoteCount": 0, "likeCount": 0}


class FakeBackend(Backend):
    """Symuluje X: 'gesty' przedzial ma wiecej wpisow niz limit okna."""
    name = "fake"

    def __init__(self, tweets):
        self.tweets = tweets
        self.queries = []

    async def search(self, q, limit, product="Latest"):
        self.queries.append(q)
        parts = dict(p.split(":", 1) for p in q.split() if p.startswith(("since_time:", "until_time:")))
        s, e = int(parts["since_time"]), int(parts["until_time"])
        hits = [t for t in self.tweets if s <= t["date"].timestamp() < e][:limit]
        for i in range(0, len(hits), 20):
            yield {"page": i}, hits[i:i + 20]

    async def health(self):
        return {"active": 1, "restricted": 0, "accounts": []}


@pytest.fixture
def cfg(tmp_path):
    y = {"project": {"name": "t", "data_dir": "d"},
         "pacing": {"pause_min": 0, "pause_max": 0, "long_break_every": 0},
         "search": {"window_hours": 24, "min_window_minutes": 60, "window_cap": 50, "settle_hours": 0},
         "context": {"replies_for": "none", "quotes": False},
         "jobs": [{"name": "h", "type": "hashtag", "tags": ["test"], "variants": "none",
                   "since": "2026-01-01", "until": "2026-01-03"}]}
    p = tmp_path / "p.yaml"
    p.write_text(yaml.safe_dump(y), encoding="utf-8")
    return C.load(p)


def test_variants():
    assert tag_variants("#Dezinformacja") == ["Dezinformacja"]
    assert "zolnierze" in [v.lower() for v in tag_variants("żołnierze")]
    assert "voyna" in tag_variants("война")


def test_queries_user():
    qs = job_queries({"type": "user", "login": "@abc", "include_replies": False, "lang": "pl"})
    assert qs == [("search:from", "from:abc -filter:replies lang:pl")]


def test_split_edges_and_embedded():
    orig = mk_tweet(1, datetime.now(timezone.utc), uid=2, uname="b")
    rt = mk_tweet(10, datetime.now(timezone.utc), uid=3, uname="c", rt=orig,
                  links=[{"url": "https://www.example.com/x", "tcourl": "https://t.co/1"}])
    parts = split_tweet(rt)
    assert parts["tweet"]["is_retweet"] and parts["tweet"]["retweetedTweetId"] == 1
    assert [e["type"] for e in parts["edges"]] == ["retweet"]
    assert parts["links"][0]["domain"] == "example.com"
    assert len(parts["embedded"]) == 1


def test_adaptive_split_and_resume(cfg):
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    # dzien 1: 200 wpisow w 12 godzinach (gesto), dzien 2: 10 wpisow
    tweets = [mk_tweet(i, base + timedelta(seconds=216 * i)) for i in range(200)]
    tweets += [mk_tweet(1000 + i, base + timedelta(days=1, hours=i)) for i in range(10)]
    fb = FakeBackend(tweets)
    store = Store(cfg["_data_dir"])
    asyncio.run(Collector(cfg, fb, store).run())
    store2 = Store(cfg["_data_dir"])
    assert len(store2.tweet_ids) == 210, "adaptacyjny podzial powinien odzyskac wszystkie wpisy"
    wins = [r for r in store2.iter("manifest") if r.get("event") == "window"]
    assert any(w["status"] == "split" for w in wins)
    n_before = len(fb.queries)
    asyncio.run(Collector(cfg, fb, store2).run())
    assert len(fb.queries) == n_before, "zamkniete okna nie powinny byc powtarzane"


def test_saturation_flagged(cfg):
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    fb = FakeBackend([mk_tweet(i, base + timedelta(seconds=10 * i)) for i in range(200)])
    store = Store(cfg["_data_dir"])
    asyncio.run(Collector(cfg, fb, store).run())
    wins = [r for r in Store(cfg["_data_dir"]).iter("manifest") if r.get("event") == "window"]
    assert any(w["status"] == "saturated" for w in wins), "utrata danych musi byc jawnie oznaczona"


def test_reports_and_pseudo(cfg, monkeypatch):
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    fb = FakeBackend([mk_tweet(i, base + timedelta(hours=i), uid=i % 3 + 1, uname=f"u{i % 3}",
                               text=f"@u1 wpis {i}") for i in range(20)])
    store = Store(cfg["_data_dir"])
    asyncio.run(Collector(cfg, fb, store).run())
    store = Store(cfg["_data_dir"])
    coverage(cfg, store, plot=False)
    assert (store.root / "coverage_report.md").exists()
    monkeypatch.setenv("XC_SALT", "sekret")
    export(cfg, store, pseudonymize=True, fmt=["csv", "json"])
    data = json.loads((store.root / "export_pseudo" / "tweets.json").read_text(encoding="utf-8"))
    assert data and all(str(r["user"]["id"]).startswith("u_") for r in data)
    assert "@u1" not in data[0]["rawContent"]


def test_pseudonymizer_public(cfg):
    cfg["privacy"]["public_accounts"] = ["prezydentpl"]
    ps = Pseudonymizer(cfg, {5: {"username": "prezydentpl"}}, enabled=False)
    assert ps.uid(7) == 7
    import os
    os.environ["XC_SALT"] = "s"
    ps = Pseudonymizer(cfg, {5: {"username": "prezydentpl"}}, enabled=True)
    assert ps.uid(5) == 5 and ps.uid(7).startswith("u_")
    assert ps.text("@prezydentpl i @kowalski").startswith("@prezydentpl i @u_")


def test_normalize_text():
    assert normalize_text("Hej @abc zobacz https://x.com/1 \U0001F600") == "Hej <USER> zobacz <URL> <EMOJI>"


def test_raw_fixture_parses():
    """Wrzuc prawdziwa surowa odpowiedz X do tests/fixtures/*.json.gz (z katalogu raw/),
    aby wykryc zmiane formatu po aktualizacji twscrape/X."""
    files = list(FIX.glob("*.jsonl.gz"))
    if not files:
        pytest.skip("brak zapisanych odpowiedzi w tests/fixtures")
    from twscrape import models as M
    n = 0
    for f in files:
        with gzip.open(f, "rt", encoding="utf-8") as fh:
            for line in fh:
                rec = json.loads(line)
                if rec.get("_kind") in ("search", "timeline", "replies", "quotes"):
                    class R:  # minimalny odpowiednik odpowiedzi HTTP
                        def json(self, _p=rec["payload"]):
                            return _p
                    n += len(list(M.parse_tweets(R())))
    assert n > 0, "parser nie odczytal zadnego wpisu - prawdopodobnie zmienil sie format X"
