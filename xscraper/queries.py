"""Budowanie zapytan: warianty hashtagow, transliteracja, snowball."""
from __future__ import annotations

import unicodedata
from collections import Counter

PL = str.maketrans("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ", "acelnoszzACELNOSZZ")

# Uproszczona transliteracja cyrylicy (ros./ukr.) -> lacinka i z powrotem dla popularnych liter
CYR2LAT = {"а": "a", "б": "b", "в": "v", "г": "g", "ґ": "g", "д": "d", "е": "e", "ё": "e", "є": "ye",
           "ж": "zh", "з": "z", "и": "i", "і": "i", "ї": "yi", "й": "y", "к": "k", "л": "l", "м": "m",
           "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh",
           "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "", "ы": "y", "ь": "", "э": "e",
           "ю": "yu", "я": "ya"}


def strip_diacritics(s: str) -> str:
    s = s.translate(PL)
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def cyr_to_lat(s: str) -> str:
    return "".join(CYR2LAT.get(c, CYR2LAT.get(c.lower(), c)) for c in s)


def has_cyrillic(s: str) -> bool:
    return any("\u0400" <= c <= "\u04FF" for c in s)


def tag_variants(tag: str, auto: bool = True) -> list[str]:
    tag = tag.lstrip("#")
    out = [tag]
    if auto:
        nd = strip_diacritics(tag)
        if nd.lower() != tag.lower():
            out.append(nd)
        if has_cyrillic(tag):
            out.append(cyr_to_lat(tag))
    seen, res = set(), []
    for t in out:  # hashtagi na X nie rozrozniaja wielkosci liter
        if t.lower() not in seen:
            seen.add(t.lower())
            res.append(t)
    return res


def job_queries(job: dict) -> list[tuple[str, str]]:
    """Zwraca liste (etykieta_strategii, zapytanie_bazowe) dla wyszukiwania."""
    lang = f" lang:{job['lang']}" if job.get("lang") else ""
    extra = f" {job['extra']}" if job.get("extra") else ""
    t = job["type"]
    if t == "hashtag":
        tags = []
        for tag in list(job.get("tags") or []) + list(job.get("related") or []):
            tags += tag_variants(tag, job.get("variants", "auto") == "auto")
        seen, qs = set(), []
        for tg in tags:
            if tg.lower() not in seen:
                seen.add(tg.lower())
                qs.append((f"search:#{tg}", f"#{tg}{lang}{extra}"))
        return qs
    if t == "query":
        return [("search:query", f"{job['query']}{lang}{extra}")]
    if t == "user":
        rep = "" if job.get("include_replies", True) else " -filter:replies"
        return [(f"search:from", f"from:{job['login'].lstrip('@')}{rep}{lang}{extra}")]
    raise ValueError(f"Nieznany typ zadania: {t}")


def snowball(tweets, known: list[str], top: int = 50) -> list[dict]:
    known_l = {k.lower().lstrip("#") for k in known}
    c, docs = Counter(), Counter()
    for t in tweets:
        tags = {h.lower() for h in (t.get("hashtags") or [])}
        if tags & known_l:
            for h in tags - known_l:
                c[h] += 1
        for h in tags:
            docs[h] += 1
    return [{"hashtag": h, "cooccurrences": n, "total_in_corpus": docs[h]} for h, n in c.most_common(top)]
