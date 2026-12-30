"""Glowna logika zbierania: adaptacyjne okna, wiele strategii, kontekst, manifest."""
from __future__ import annotations

import asyncio
import logging
import platform
import uuid
from datetime import datetime, timedelta, timezone

from . import __version__
from .config import to_dt
from .normalize import split_tweet, user_record
from .pacing import HealthError, Pacer, check_health, notify
from .queries import job_queries
from .store import Store, now_iso

log = logging.getLogger("xscraper.collector")


class Collector:
    def __init__(self, cfg: dict, backend, store: Store, pacer: Pacer | None = None):
        self.cfg, self.b, self.s = cfg, backend, store
        self.pacer = pacer or Pacer(cfg)
        self.run_id = uuid.uuid4().hex[:12]
        self.errors = 0

    # ------------------------------------------------------------ manifest
    def manifest(self, **rec):
        self.s.append("manifest", {"run_id": self.run_id, "ts": now_iso(), **rec})

    def run_header(self):
        self.manifest(event="run_start", xscraper=__version__, backend=self.b.name,
                      versions=self.b.versions(), python=platform.python_version(),
                      config=self.cfg["_config_path"], config_sha256=self.cfg["_config_sha256"])

    # ------------------------------------------------------------ ingest
    def ingest(self, t: dict, job: str, via: str, query: str | None, depth: int = 0) -> bool:
        parts = split_tweet(t)
        new = self.s.add_tweet({**parts["tweet"], "_first_job": job, "_first_via": via,
                                "_collected_at": now_iso(), "_run_id": self.run_id})
        self.s.add_provenance(parts["tweet"]["id"], job, via, query)
        if parts["user"]:
            self.s.add_user_obs(parts["user"], via="tweet")
        for e in parts["edges"]:
            self.s.add_edge(e)
        for m in parts["media"]:
            self.s.add_media(m)
        for ln in parts["links"]:
            self.s.add_link(ln)
        if depth == 0:
            for emb in parts["embedded"]:
                self.ingest(emb, job, f"{via}:embedded", query, depth=1)
        return new

    async def consume(self, agen, job, via, query, kind):
        fetched = new = 0
        async for raw, items in agen:
            if raw is not None:
                self.s.raw(kind, {"job": job, "via": via, "query": query}, raw)
            for t in items:
                fetched += 1
                new += self.ingest(t, job, via, query)
        return fetched, new

    async def guarded(self, coro_factory, label):
        """Wykonuje operacje z obsluga bledow i licznikiem kolejnych porazek."""
        p = self.cfg["pacing"]
        try:
            res = await coro_factory()
            self.errors = 0
            return res
        except HealthError:
            raise
        except Exception as e:
            self.errors += 1
            log.exception("Blad (%s): %s", label, e)
            self.manifest(event="error", label=label, error=repr(e)[:500])
            if self.errors >= p["max_consecutive_errors"]:
                notify(self.cfg, "xscraper: przerwano", f"{self.errors} bledow z rzedu, ostatni: {e!r}"[:300])
                raise
            await asyncio.sleep(p["error_backoff_seconds"] * self.errors)
            return None

    # ------------------------------------------------------------ adaptive search
    async def search_window(self, job, via, base_q, start: datetime, end: datetime, now: datetime):
        sc = self.cfg["search"]
        key = f"win|{job}|{base_q}|{int(start.timestamp())}|{int(end.timestamp())}"
        if self.s.is_done(key):
            return
        await check_health(self.b, self.cfg)
        q = f"{base_q} since_time:{int(start.timestamp())} until_time:{int(end.timestamp())}"
        cap = int(sc["window_cap"])
        res = await self.guarded(
            lambda: self.consume(self.b.search(q, cap, sc["product"]), job, via, q, "search"), q)
        if res is None:
            return  # blad - okno nie zamkniete, zostanie powtorzone przy nastepnym uruchomieniu
        fetched, new = res
        saturated = fetched >= cap
        can_split = (end - start) > timedelta(minutes=sc["min_window_minutes"]) * 2
        status = "split" if (saturated and can_split) else ("saturated" if saturated else "ok")
        self.manifest(event="window", job=job, via=via, query=q, window_start=start.isoformat(),
                      window_end=end.isoformat(), fetched=fetched, new=new, status=status)
        log.info("[%s] %s..%s  pobrane=%d nowe=%d  %s  (korpus: %d)", job, start.strftime("%Y-%m-%d %H:%M"),
                 end.strftime("%Y-%m-%d %H:%M"), fetched, new, status, len(self.s.tweet_ids))
        await self.pacer.step()
        if status == "split":
            mid = start + (end - start) / 2
            await self.search_window(job, via, base_q, start, mid, now)
            await self.search_window(job, via, base_q, mid, end, now)
        if end < now - timedelta(hours=sc["settle_hours"]):
            self.s.mark_done(key, {"fetched": fetched, "status": status})

    async def run_search(self, job: dict):
        now = datetime.now(timezone.utc)
        since = to_dt(job.get("since")) or now - timedelta(days=30)
        until = to_dt(job.get("until")) or now
        until = min(until, now)
        step = timedelta(hours=job.get("window_hours") or self.cfg["search"]["window_hours"])
        for via, base_q in job_queries(job):
            log.info("Zadanie %s - strategia %s: %s", job["name"], via, base_q)
            cur = since
            while cur < until:
                nxt = min(cur + step, until)
                await self.search_window(job["name"], via, base_q, cur, nxt, now)
                cur = nxt

    # ------------------------------------------------------------ user strategies
    async def run_user(self, job: dict):
        login = job["login"].lstrip("@")
        strategies = job.get("strategies") or ["search", "timeline"]
        user = await self.guarded(lambda: self.b.user_by_login(login), f"profile @{login}")
        if not user:
            log.error("Nie znaleziono konta @%s", login)
            self.manifest(event="user_missing", job=job["name"], login=login)
            return
        self.s.add_user_obs(user_record(user), via="profile")
        uid = int(user["id"])
        if "search" in strategies:
            await self.run_search(job)
        for strat, replies in (("timeline", False), ("timeline_replies", True)):
            if strat not in strategies:
                continue
            key = f"tl|{job['name']}|{strat}|{datetime.now(timezone.utc).date()}"
            if self.s.is_done(key):
                continue
            lim = int(job.get("timeline_limit", 3200))
            res = await self.guarded(lambda: self.consume(self.b.user_tweets(uid, lim, replies),
                                                          job["name"], strat, f"timeline:@{login}", strat), strat)
            if res:
                self.manifest(event="timeline", job=job["name"], via=strat, login=login,
                              fetched=res[0], new=res[1], status="ok")
                log.info("[%s] %s: pobrane=%d nowe=%d", job["name"], strat, *res)
                self.s.mark_done(key)
            await self.pacer.step()

    # ------------------------------------------------------------ context
    def job_seed_tweets(self, job_name: str) -> list[dict]:
        ids = {k[0] for k in self.s.prov_keys
               if k[1] == job_name and k[2].startswith(("search:", "timeline")) and "embedded" not in k[2]}
        return [t for t in self.s.iter("tweets") if int(t["id"]) in ids and not t.get("is_retweet")]

    async def run_context(self, job: dict):
        c = {**self.cfg["context"], **(job.get("context") or {})}
        if c["replies_for"] == "none" and not c["quotes"] and not c["retweeters"]:
            return
        seeds = self.job_seed_tweets(job["name"])
        eng = lambda t: (t.get("replyCount") or 0) + (t.get("retweetCount") or 0) + (t.get("quoteCount") or 0)
        seeds.sort(key=eng, reverse=True)
        if c["replies_for"] == "top":
            seeds = seeds[: int(c["replies_top_n"])]
        log.info("[%s] kontekst dla %d wpisow", job["name"], len(seeds))
        for t in seeds:
            tid = int(t["id"])
            if c["replies_for"] != "none" and (t.get("replyCount") or 0) > 0:
                await self._ctx(job, "replies", tid, lambda: self.consume(
                    self.b.replies(tid, int(c["replies_limit"])), job["name"], "context:replies", f"replies:{tid}", "replies"))
            if c["quotes"] and (t.get("quoteCount") or 0) > 0:
                q = f"quoted_tweet_id:{tid}"
                await self._ctx(job, "quotes", tid, lambda: self.consume(
                    self.b.search(q, int(c["quotes_limit"]), "Latest"), job["name"], "context:quotes", q, "quotes"))
            if c["retweeters"] and (t.get("retweetCount") or 0) > 0:
                await self._ctx(job, "retweeters", tid, lambda: self._retweeters(job, t, int(c["retweeters_limit"])))

    async def _ctx(self, job, kind, tid, factory):
        key = f"ctx|{kind}|{tid}"
        if self.s.is_done(key):
            return
        await check_health(self.b, self.cfg)
        res = await self.guarded(factory, f"{kind}:{tid}")
        if res is not None:
            self.manifest(event="context", job=job["name"], kind=kind, tweet_id=tid,
                          fetched=res[0], new=res[1], status="ok")
            self.s.mark_done(key)
        await self.pacer.step()

    async def _retweeters(self, job, t, limit):
        fetched = 0
        dst = t.get("user") or {}
        async for raw, users in self.b.retweeters(int(t["id"]), limit):
            if raw is not None:
                self.s.raw("retweeters", {"tweet_id": t["id"]}, raw)
            for u in users:
                fetched += 1
                self.s.add_user_obs(user_record(u), via="retweeters")
                self.s.add_edge({"type": "retweet", "src_id": int(u["id"]), "src_username": u.get("username"),
                                 "dst_id": dst.get("id"), "dst_username": dst.get("username"),
                                 "tweet_id": int(t["id"]), "date": None, "_via": "retweeters"})
        return fetched, fetched

    # ------------------------------------------------------------ run
    async def run(self, only: list[str] | None = None, context: bool = True):
        self.run_header()
        try:
            for job in self.cfg["jobs"]:
                if only and job["name"] not in only:
                    continue
                if job.get("enabled") is False:
                    continue
                log.info("=== Zadanie: %s (%s) ===", job["name"], job["type"])
                if job["type"] == "user":
                    await self.run_user(job)
                else:
                    await self.run_search(job)
                if context:
                    await self.run_context(job)
            self.manifest(event="run_end", corpus=len(self.s.tweet_ids))
            log.info("Koniec. Korpus: %d wpisow", len(self.s.tweet_ids))
        finally:
            self.s.close()
