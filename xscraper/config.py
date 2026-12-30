"""Wczytywanie konfiguracji projektu (YAML) z wartosciami domyslnymi."""
from __future__ import annotations

import copy
import hashlib
import json
from datetime import date, datetime, timezone
from pathlib import Path

import yaml

DEFAULTS: dict = {
    "project": {"name": "projekt", "data_dir": None, "description": "", "researcher": ""},
    "backend": "twscrape",
    "accounts_db": "accounts.db",
    "proxy": None,
    "pacing": {
        "pause_min": 3.0, "pause_max": 9.0,
        "active_hours": None,            # np. [7, 23] - poza tymi godzinami program czeka
        "long_break_every": 40,
        "long_break_seconds": [120, 420],
        "max_consecutive_errors": 5,
        "error_backoff_seconds": 60,
    },
    "search": {
        "window_hours": 24,
        "min_window_minutes": 60,
        "window_cap": 1000,
        "product": "Latest",
        "settle_hours": 2,              # okna konczace sie pozniej niz teraz-settle nie sa zamykane
    },
    "jobs": [],
    "context": {
        "replies_for": "top",            # none | top | all
        "replies_top_n": 50,
        "replies_limit": 300,
        "quotes": True,
        "quotes_limit": 300,
        "retweeters": False,
        "retweeters_limit": 200,
        "profiles": True,
    },
    "snapshots": {"ages_hours": [24, 168, 720], "max_per_run": 500, "jobs": None, "batch": 100},
    "links": {"resolve": True, "wayback": False, "lowcred_list": None, "timeout": 10,
              "shorteners": ["bit.ly", "tinyurl.com", "ow.ly", "buff.ly", "t.ly", "is.gd",
                             "dlvr.it", "goo.gl", "rebrand.ly", "shorturl.at", "cutt.ly", "t.me"]},
    "media": {"download": False, "types": ["photo", "video_thumb"], "phash_distance": 6},
    "analysis": {
        "neardup_threshold": 0.8, "neardup_min_accounts": 3, "shingle": 3,
        "coretweet_seconds": 60, "coretweet_min_count": 3,
        "sync_bucket_seconds": 60, "sync_min_posts": 20, "sync_threshold": 0.5, "sync_max_users": 2000,
        "creation_min_accounts": 5,
        "embedding_model": "intfloat/multilingual-e5-base",
        "min_topic_size": 15,
    },
    "privacy": {"public_accounts": [], "salt_env": "XC_SALT", "raw_retention_days": 365},
    "notify": {"webhook": None},
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def to_dt(v, end: bool = False) -> datetime | None:
    """Zamienia date/str z YAML na datetime UTC. None -> None (= teraz)."""
    if v is None or v == "now":
        return None
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day, tzinfo=timezone.utc)
    s = str(v)
    dt = datetime.fromisoformat(s)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def load(path: str | Path) -> dict:
    path = Path(path).resolve()
    user = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    cfg = _merge(DEFAULTS, user)
    base = path.parent
    dd = cfg["project"]["data_dir"] or f"data/{cfg['project']['name']}"
    cfg["_data_dir"] = str((base / dd).resolve())
    cfg["_accounts_db"] = str((base / cfg["accounts_db"]).resolve())
    cfg["_config_path"] = str(path)
    cfg["_config_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    lc = cfg["links"].get("lowcred_list")
    cfg["links"]["_lowcred_path"] = str((base / lc).resolve()) if lc else None
    names = [j.get("name") for j in cfg["jobs"]]
    if len(names) != len(set(names)) or None in names:
        raise ValueError("Kazde zadanie (jobs) musi miec unikalne pole 'name'.")
    return cfg


def dump_effective(cfg: dict) -> str:
    return json.dumps({k: v for k, v in cfg.items() if not k.startswith("_")},
                      indent=2, ensure_ascii=False, default=str)
