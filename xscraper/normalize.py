"""Split a twscrape record (Tweet.dict()) into tables: tweets, users, edges, media, links."""
from __future__ import annotations

from urllib.parse import urlparse

from .store import jdefault

USER_FIELDS = ["id", "username", "displayname", "rawDescription", "created", "followersCount",
               "friendsCount", "statusesCount", "favouritesCount", "listedCount", "mediaCount",
               "location", "profileImageUrl", "protected", "verified", "blue", "blueType",
               "descriptionLinks", "pinnedIds", "url"]


def domain_of(url: str | None) -> str | None:
    if not url:
        return None
    try:
        host = urlparse(url).netloc.lower()
    except ValueError:
        return None
    host = host.split("@")[-1].split(":")[0]
    return host[4:] if host.startswith("www.") else host or None


def _iso(v):
    return jdefault(v) if v is not None and not isinstance(v, (str, int, float, bool, list, dict)) else v


def user_record(u: dict) -> dict:
    rec = {k: _iso(u.get(k)) for k in USER_FIELDS if k in u}
    rec["id"] = int(u["id"])
    return rec


def split_tweet(t: dict) -> dict:
    """Return {'tweet', 'user', 'edges', 'media', 'links', 'embedded'}."""
    user = t.get("user") or {}
    uid = int(user["id"]) if user.get("id") is not None else None
    uname = user.get("username")
    date = _iso(t.get("date"))
    tid = int(t["id"])

    rt = t.get("retweetedTweet")
    qt = t.get("quotedTweet")
    embedded = [x for x in (rt, qt) if isinstance(x, dict) and x.get("id")]

    tweet = {k: _iso(v) for k, v in t.items() if k not in ("user", "retweetedTweet", "quotedTweet", "media")}
    tweet["id"] = tid
    tweet["date"] = date
    tweet["user"] = {"id": uid, "username": uname, "displayname": user.get("displayname")}
    tweet["retweetedTweetId"] = int(rt["id"]) if isinstance(rt, dict) and rt.get("id") else t.get("retweetedTweetId")
    tweet["quotedTweetId"] = int(qt["id"]) if isinstance(qt, dict) and qt.get("id") else t.get("quotedTweetId")
    tweet["is_retweet"] = tweet["retweetedTweetId"] is not None
    tweet["media_count"] = 0

    edges = []

    def edge(typ, dst):
        if uid is None or not dst or dst.get("id") is None:
            return
        edges.append({"type": typ, "src_id": uid, "src_username": uname,
                      "dst_id": int(dst["id"]), "dst_username": dst.get("username"),
                      "tweet_id": tid, "date": date})

    if isinstance(rt, dict):
        edge("retweet", rt.get("user") or {})
    if isinstance(qt, dict):
        edge("quote", qt.get("user") or {})
    if t.get("inReplyToUser"):
        edge("reply", t["inReplyToUser"])
    if not isinstance(rt, dict):  # mentions inside a RT belong to the original post
        for m in t.get("mentionedUsers") or []:
            edge("mention", m)

    media = []
    m = t.get("media") or {}
    for p in m.get("photos") or []:
        media.append({"tweet_id": tid, "type": "photo", "url": p.get("url"), "alt": p.get("altText")})
    for v in m.get("videos") or []:
        variants = [x for x in (v.get("variants") or []) if x.get("contentType") == "video/mp4"]
        best = max(variants, key=lambda x: x.get("bitrate") or 0)["url"] if variants else None
        media.append({"tweet_id": tid, "type": "video", "url": best or v.get("thumbnailUrl"),
                      "thumb": v.get("thumbnailUrl"), "duration": v.get("duration"), "views": v.get("views")})
    for a in m.get("animated") or []:
        media.append({"tweet_id": tid, "type": "animated", "url": a.get("videoUrl"), "thumb": a.get("thumbnailUrl")})
    media = [x for x in media if x.get("url")]
    tweet["media_count"] = len(media)

    links = []
    for ln in t.get("links") or []:
        url = ln.get("url")
        if url:
            links.append({"tweet_id": tid, "user_id": uid, "date": date, "url": url,
                          "tcourl": ln.get("tcourl"), "domain": domain_of(url)})

    return {"tweet": tweet, "user": user_record(user) if uid is not None else None,
            "edges": edges, "media": media, "links": links, "embedded": embedded}
