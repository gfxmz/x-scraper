"""Tempo pracy przypominajace czlowieka, zdrowie kont i powiadomienia."""
from __future__ import annotations

import asyncio
import json
import logging
import random
import urllib.request
from datetime import datetime, timedelta

log = logging.getLogger("xscraper.pacing")


class Pacer:
    def __init__(self, cfg: dict):
        self.c = cfg["pacing"]
        self.n = 0

    async def wait_active_hours(self):
        ah = self.c.get("active_hours")
        if not ah:
            return
        start, end = ah
        now = datetime.now()
        if start <= now.hour < end:
            return
        nxt = now.replace(hour=start, minute=0, second=0, microsecond=0)
        if now.hour >= end:
            nxt += timedelta(days=1)
        secs = (nxt - now).total_seconds() + random.uniform(0, 900)
        log.info("Poza godzinami aktywnosci %s - czekam %.0f min", ah, secs / 60)
        await asyncio.sleep(secs)

    async def step(self):
        self.n += 1
        await self.wait_active_hours()
        every = self.c.get("long_break_every") or 0
        if every and self.n % every == 0:
            lo, hi = self.c["long_break_seconds"]
            s = random.uniform(lo, hi)
            log.info("Dluzsza przerwa %.0f s", s)
            await asyncio.sleep(s)
        else:
            await asyncio.sleep(random.uniform(self.c["pause_min"], self.c["pause_max"]))


def notify(cfg: dict, title: str, msg: str):
    """Powiadomienie: log + opcjonalny webhook (ntfy.sh, Discord, Slack, Mattermost)."""
    log.warning("%s: %s", title, msg)
    url = (cfg.get("notify") or {}).get("webhook")
    if not url:
        return
    try:
        if "ntfy" in url:
            req = urllib.request.Request(url, data=msg.encode(), headers={"Title": title})
        else:
            body = json.dumps({"content": f"**{title}** {msg}", "text": f"{title}: {msg}"}).encode()
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10)
    except Exception as e:  # powiadomienie nie moze zatrzymac zbierania
        log.error("Nie udalo sie wyslac powiadomienia: %s", e)


class HealthError(RuntimeError):
    pass


async def check_health(backend, cfg: dict) -> dict:
    h = await backend.health()
    if h["active"] == 0:
        notify(cfg, "xscraper: brak kont",
               f"Brak aktywnych kont (ograniczonych/read-only: {h['restricted']}). Zbieranie wstrzymane.")
        raise HealthError("Brak aktywnych kont")
    if h["restricted"]:
        notify(cfg, "xscraper: konto ograniczone", f"{h['restricted']} kont w trybie ograniczonym")
    return h
