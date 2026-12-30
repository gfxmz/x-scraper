"""Swappable collection backends. The Collector only knows the Backend interface.

Every streaming method returns an async generator of (raw_payload | None, [objects]) pairs,
where objects are dicts in twscrape format (Tweet.dict() / User.dict()).
"""
from __future__ import annotations

import logging
from typing import AsyncIterator

log = logging.getLogger("xscraper.backend")


class Backend:
    name = "abstract"

    async def search(self, q: str, limit: int, product: str) -> AsyncIterator[tuple]:
        raise NotImplementedError
        yield

    async def user_by_login(self, login: str) -> dict | None:
        raise NotImplementedError

    async def user_by_id(self, uid: int) -> dict | None:
        raise NotImplementedError

    async def user_tweets(self, uid: int, limit: int, replies: bool) -> AsyncIterator[tuple]:
        raise NotImplementedError
        yield

    async def replies(self, tid: int, limit: int) -> AsyncIterator[tuple]:
        raise NotImplementedError
        yield

    async def retweeters(self, tid: int, limit: int) -> AsyncIterator[tuple]:
        raise NotImplementedError
        yield

    async def tweets_by_ids(self, ids: list[int]) -> tuple:
        """Return (raw, {id: dict|None})."""
        raise NotImplementedError

    async def health(self) -> dict:
        return {"active": 1, "restricted": 0, "accounts": []}

    def versions(self) -> dict:
        return {}


class TwscrapeBackend(Backend):
    name = "twscrape"

    def __init__(self, accounts_db: str, proxy: str | None = None):
        from twscrape import API
        from twscrape import models as M
        self.M = M
        self.api = API(accounts_db, proxy=proxy)

    @staticmethod
    def _raw(rep):
        try:
            return rep.json()
        except Exception:
            return None

    async def _tweet_pages(self, gen, limit):
        n = 0
        async for rep in gen:
            items = [t.dict() for t in self.M.parse_tweets(rep)]
            n += len(items)
            yield self._raw(rep), items
            if 0 < limit <= n:
                break

    async def search(self, q, limit, product="Latest"):
        async for x in self._tweet_pages(self.api.search_raw(q, limit=limit, kv={"product": product}), limit):
            yield x

    async def user_by_login(self, login):
        u = await self.api.user_by_login(login)
        return u.dict() if u else None

    async def user_by_id(self, uid):
        u = await self.api.user_by_id(uid)
        return u.dict() if u else None

    async def user_tweets(self, uid, limit, replies=False):
        fn = self.api.user_tweets_and_replies_raw if replies else self.api.user_tweets_raw
        async for x in self._tweet_pages(fn(uid, limit=limit), limit):
            yield x

    async def replies(self, tid, limit):
        async for x in self._tweet_pages(self.api.tweet_replies_raw(tid, limit=limit), limit):
            yield x

    async def retweeters(self, tid, limit):
        n = 0
        async for rep in self.api.retweeters_raw(tid, limit=limit):
            items = [u.dict() for u in self.M.parse_users(rep)]
            n += len(items)
            yield self._raw(rep), items
            if 0 < limit <= n:
                break

    async def tweets_by_ids(self, ids):
        rep = await self.api.tweets_by_ids_raw(list(ids))
        if rep is None:
            return None, {i: None for i in ids}
        found = {}
        for t in self.M.parse_tweets(rep):
            found[int(t.id)] = t.dict()
        return self._raw(rep), {i: found.get(int(i)) for i in ids}

    async def health(self):
        accs = await self.api.pool.accounts_info()
        return {"active": sum(1 for a in accs if a["active"] and not a.get("restricted")),
                "restricted": sum(1 for a in accs if a.get("restricted")),
                "accounts": [{k: str(v) for k, v in a.items()} for a in accs]}

    def versions(self):
        from importlib.metadata import version
        return {"twscrape": version("twscrape")}


class ScweetBackend(Backend):
    """Fallback backend (https://github.com/Altimis/Scweet). A skeleton to complete
    if twscrape stops working: implement the same methods, returning dicts
    in twscrape format (fields: id, date, user{id,username,...}, rawContent, ...)."""
    name = "scweet"

    def __init__(self, *a, **k):
        raise NotImplementedError("The Scweet backend is not implemented yet - see backends.py")


def make_backend(cfg: dict) -> Backend:
    name = cfg.get("backend", "twscrape")
    if name == "twscrape":
        return TwscrapeBackend(cfg["_accounts_db"], cfg.get("proxy"))
    if name == "scweet":
        return ScweetBackend(cfg)
    raise ValueError(f"Unknown backend: {name}")
