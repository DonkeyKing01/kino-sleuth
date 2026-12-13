#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Film identification and production facts from Wikipedia and Wikidata (no key, no account).

  film.py id --title "花样年华" [--title "In the Mood for Love"] [--year 2000] --out film.json
  film.py search --title "<candidate>" [--lang zh]           # list Wikipedia candidates only
  film.py films-at --at 48.8584,2.2945 --radius 1.5 --out films_at.json   # what else was shot here

`id` turns a title guess (from reverse image search, OCR of a subtitle, or the user) into a film
record: director, year, colour, aspect ratio, external ids, Wikidata filming/narrative locations, and
the Wikipedia sentences that say where and how it was shot. Those sentences are the film's own
account of itself; the still still has to agree with them.

Requests are kept low on purpose. The titles plus disambiguated film variants ("Title (film)",
"Title (电影)") are looked up directly in one batch request per language edition; a search is issued
only for titles that returned nothing film-like. When the winning article has fewer than three filming
sentences and a companion language edition exists (via Wikidata sitelinks), its filming sentences are
merged in. Every reply is cached under .kino-cache/wikipedia for a week, and requests use a
Wikimedia-compliant User-Agent and are spaced out.

Wikipedia text is quoted verbatim and kept with its URL. It is a lead, not proof: a sentence that says
"filmed in Bangkok" does not make a Bangkok street the place in the frame.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _vendor  # noqa: E402

WD_API = "https://www.wikidata.org/w/api.php"
SPARQL = "https://query.wikidata.org/sparql"
FILM_TYPES = {"Q11424", "Q24869", "Q202866", "Q506240", "Q226730", "Q29168811", "Q1361932", "Q20650540",
              "Q1054574", "Q130232", "Q959790", "Q153723", "Q2075980"}

STRONG_EN = re.compile(
    r"(film(?:ed|ing)\s+(?:in|on|at|around|near|throughout)|shot\s+(?:in|on|at|around|near|on location)|"
    r"on location|backlot|soundstage|sound stage|studio\s+(?:lot|set|stage|backlot)|"
    r"(?:set|sets|set pieces?)\s+(?:was|were)\s+(?:built|constructed|created|erected)|"
    r"built\s+(?:on|for)\s+the\s+(?:set|film|backlot)|second\s+unit|"
    r"exteriors?\s+(?:were\s+)?(?:shot|filmed)|matte painting|rear projection|process photography|"
    r"miniature|green screen|principal photography)", re.I)
STRONG_ZH = re.compile(r"(拍摄|拍攝|取景|外景|实景|實景|棚内|棚內|摄影棚|攝影棚|搭景|布景|内景|內景|外景地|取景地|绿幕|綠幕|微缩|微縮|模型拍摄|后期合成|後期合成)")
SECTION_EN = re.compile(r"^==+\s*(Filming|Production|Development|Principal photography|Location)", re.I)
SECTION_ZH = re.compile(r"^==+\s*(拍摄|拍攝|制作|製作|制作过程|製作過程|拍摄过程|拍攝過程|外景|取景)")

FILM_LEAD_EN = re.compile(r"\b(is|was)\s+(a|an|the)\s+(\d{4}\s+)?[\w\s,\-']{0,60}?\b(film|movie)\b", re.I)
FILM_LEAD_ZH = re.compile(r"(是|为|為)\s*(一部)?\s*(\d{4}\s*年)?[^。]{0,30}(电影|影片|電影|film)")
NOT_FILM_LEAD = re.compile(
    r"(television series|TV series|电视剧|電視劇|小说|小說|novel|song|歌曲|album|专辑|專輯|"
    r"video game|电子游戏|電子遊戲|漫画|漫畫|manga|band|乐队|樂團|"
    r"may refer to|can refer to|disambiguation|可以指|消歧义|消歧義)", re.I)
YEAR_RE = re.compile(r"(?<!\d)(1[89]\d{2}|20\d{2})(?!\d)")

LABELS = ("zh", "zh-hans", "zh-hant", "zh-cn", "zh-tw", "en", "mul", "ja", "ko", "fr", "de", "it", "es")
WIKI_HEADERS = {"User-Agent": _vendor.WIKI_UA}

WIKI_GAP = 1.2          # seconds between Wikipedia requests
CACHE_TTL = 7 * 86400   # a week
_last_wiki = 0.0
_stats = {"requests": 0, "cache_hits": 0}


class Budget(RuntimeError):
    """Raised when the run's wall-clock budget is spent; callers keep whatever they already have."""


_deadline: float | None = None


def set_budget(seconds: float) -> None:
    global _deadline
    _deadline = time.monotonic() + seconds


def left() -> float:
    return 1e9 if _deadline is None else _deadline - time.monotonic()


def _wait_for_slot(last_call: float, gap: float) -> float:
    """Respect service spacing without sleeping past the lookup budget."""
    pause = max(0.0, gap - (time.monotonic() - last_call))
    if left() <= pause:
        raise Budget("time budget spent before the next request")
    if pause:
        time.sleep(pause)
    if left() <= 0:
        raise Budget("time budget spent waiting for the next request")
    return time.monotonic()


def wiki_get(lang: str, params: dict, proxy: str | None) -> dict:
    """One MediaWiki API call, cached and spaced out."""
    global _last_wiki
    url = f"https://{lang}.wikipedia.org/w/api.php?{urllib.parse.urlencode(params)}"
    key = hashlib.sha1(url.encode()).hexdigest()[:20]
    cache = _vendor.cache_dir("wikipedia") / f"{lang}_{key}.json"
    if cache.exists() and time.time() - cache.stat().st_mtime < CACHE_TTL:
        try:
            data = json.loads(cache.read_text(encoding="utf-8"))
            _stats["cache_hits"] += 1
            return data
        except ValueError:
            cache.unlink(missing_ok=True)
    _last_wiki = _wait_for_slot(_last_wiki, WIKI_GAP)
    _stats["requests"] += 1
    data = _vendor.http_json(url, proxy, timeout=40, headers=WIKI_HEADERS,
                             retries=2, backoff=4.0, deadline=_deadline)
    cache.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def _page(p: dict, lang: str) -> dict | None:
    if p.get("missing") is not None or not p.get("title"):
        return None
    return {"title": p["title"], "extract": p.get("extract", "") or "",
            "url": p.get("fullurl") or f"https://{lang}.wikipedia.org/wiki/{urllib.parse.quote(p['title'])}",
            "qid": (p.get("pageprops") or {}).get("wikibase_item"), "lang": lang}


def expand_titles(titles: list[str], lang: str, year: int | None) -> list[str]:
    """Expand raw titles with standard Wikipedia film disambiguation suffixes (zero extra requests)."""
    out: list[str] = []
    seen: set[str] = set()

    def add(s: str) -> None:
        if s and s not in seen:
            seen.add(s)
            out.append(s)

    for t in titles:
        add(t)
        if lang.startswith("zh"):
            add(f"{t} (电影)")
            add(f"{t} (電影)")
            if year:
                add(f"{t} ({year}年电影)")
                add(f"{t} ({year}年電影)")
        elif lang == "en":
            add(f"{t} (film)")
            if year:
                add(f"{t} ({year} film)")
        else:
            add(f"{t} (film)")
    return out[:45]


def wiki_pages(titles: list[str], lang: str, proxy: str | None) -> list[dict]:
    """Pages for the given titles, with intro text, URL and Wikidata id, in one request."""
    if not titles:
        return []
    try:
        d = wiki_get(lang, {"action": "query", "prop": "pageprops|extracts|info", "explaintext": 1, "exintro": 1,
                            "exlimit": 20, "redirects": 1, "inprop": "url", "titles": "|".join(titles[:45]),
                            "format": "json"}, proxy)
    except Exception as e:  # noqa: BLE001
        print(f"  {lang}.wikipedia page fetch failed: {e}", file=sys.stderr)
        return []
    out = []
    for p in d.get("query", {}).get("pages", {}).values():
        q = _page(p, lang)
        if q:
            out.append(q)
    return out


def wiki_search(title: str, lang: str, proxy: str | None, limit: int = 8) -> list[dict]:
    """Search results with their intro text and Wikidata id, in one request."""
    try:
        d = wiki_get(lang, {"action": "query", "generator": "search", "gsrsearch": title, "gsrlimit": limit,
                            "prop": "pageprops|extracts|info", "explaintext": 1, "exintro": 1, "exlimit": 20,
                            "inprop": "url", "format": "json"}, proxy)
    except Exception as e:  # noqa: BLE001
        print(f"  {lang}.wikipedia search failed for {title!r}: {e}", file=sys.stderr)
        return []
    pages = sorted(d.get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 999))
    return [q for q in (_page(p, lang) for p in pages) if q]


def wiki_full(title: str, lang: str, proxy: str | None) -> str:
    """Whole article as plain text (one request per call)."""
    try:
        d = wiki_get(lang, {"action": "query", "prop": "extracts", "explaintext": 1, "redirects": 1,
                            "titles": title, "format": "json"}, proxy)
    except Exception as e:  # noqa: BLE001
        print(f"  {lang}.wikipedia full text failed: {e}", file=sys.stderr)
        return ""
    return next(iter(d.get("query", {}).get("pages", {}).values()), {}).get("extract", "") or ""


def score_page(page: dict, titles: list[str], year: int | None) -> tuple[float, list[str]]:
    lead = page["extract"][:600]
    score, why = 0.0, []
    film_lead = FILM_LEAD_ZH if page["lang"].startswith("zh") else FILM_LEAD_EN
    is_film_lead = bool(film_lead.search(lead))
    if is_film_lead or re.search(r"\bfilm\b|电影|影片|電影", lead, re.I):
        score += 3
        why.append("summary reads like a film article")
    # Strip adaptation clauses ("based on the 1986 novel...", "改编自...小说") before checking non-film markers.
    lead_clean = re.sub(r"(?:based on|adapted from|adaptation of|改编自|改編自)[^。.!?\n]{0,80}", "", lead, flags=re.I)
    if NOT_FILM_LEAD.search(lead_clean) and not is_film_lead:
        score -= 3
        why.append("summary reads like something else")
    m = YEAR_RE.search(lead)
    if year and m:
        y = int(m.group(1))
        if y == year:
            score += 2
            why.append(f"year {y} matches")
        elif abs(y - year) == 1:
            score += 1
            why.append(f"year {y} is close")
        else:
            score -= 1
            why.append(f"year {y} differs")
    norm = lambda s: re.sub(r"[\s\W_]+", "", re.sub(r"\([^)]*\)", "", s).lower(), flags=re.UNICODE)
    if any(norm(t) == norm(page["title"]) for t in titles):
        score += 2
        why.append("title matches exactly")
    elif any(norm(t) in norm(page["title"]) or norm(page["title"]) in norm(t) for t in titles):
        score += 1
        why.append("title overlaps")
    return score, why


def split_sentences(paragraph: str) -> list[str]:
    """Split English and CJK sentences cleanly (CJK punctuation does not require trailing whitespace)."""
    parts = re.split(r"(?<=[。！？])\s*|(?<=[.!?])\s+", paragraph)
    return [x.strip() for x in parts if x.strip()]


def filming_sentences(page: dict) -> dict:
    text = page["extract"]
    lang = page["lang"]
    strong = STRONG_ZH if lang.startswith("zh") else STRONG_EN
    sec_re = SECTION_ZH if lang.startswith("zh") else SECTION_EN
    section, in_sec, sentences, sections = "", False, [], []
    for para in text.splitlines():
        p = para.strip()
        if not p:
            continue
        if p.startswith("=="):
            section = p.strip("= ").strip()
            in_sec = bool(sec_re.match(p))
            if in_sec:
                sections.append(section)
            continue
        for s in split_sentences(p):
            hit = bool(strong.search(s))
            min_len = 15 if lang.startswith("zh") else 40
            if hit or (in_sec and len(s) > min_len):
                sentences.append({"text": s, "section": section, "url": page["url"], "lang": lang, "keyword": hit})
    seen, uniq = set(), []
    for s in sentences:
        if s["text"] in seen:
            continue
        seen.add(s["text"])
        uniq.append(s)
    uniq.sort(key=lambda s: not s["keyword"])     # sentences that name a place or a method first
    return {"title": page["title"], "url": page["url"], "chars": len(text), "filming_sections": sections,
            "sentences": uniq[:60]}


_wd_last_call = 0.0
WD_GAP = 3.0


def wd_entities(qids: list[str], proxy: str | None) -> dict[str, dict]:
    """Several entities in one request, cached per id. Missing ids come back absent."""
    global _wd_last_call
    cache_dir = _vendor.cache_dir("wikidata")
    out: dict[str, dict] = {}
    missing: list[str] = []
    for q in dict.fromkeys(qids):
        f = cache_dir / f"{q}.json"
        if f.exists():
            try:
                out[q] = json.loads(f.read_text(encoding="utf-8"))
                continue
            except ValueError:
                f.unlink(missing_ok=True)
        missing.append(q)
    if not missing:
        return out
    try:
        _wd_last_call = _wait_for_slot(_wd_last_call, WD_GAP)
    except Budget:
        if out:
            return out  # cached labels are useful even when the batch cannot start
        raise
    try:
        data = _vendor.http_json(f"{WD_API}?action=wbgetentities&ids={'|'.join(missing[:50])}&format=json", proxy,
                                 timeout=40, headers=WIKI_HEADERS, retries=1, deadline=_deadline)
    except Exception:  # noqa: BLE001
        ents = {}
        for q in missing[:50]:
            if left() <= 0:
                break
            try:
                ents[q] = _vendor.http_json(f"https://www.wikidata.org/wiki/Special:EntityData/{q}.json", proxy,
                                            timeout=30, headers=WIKI_HEADERS, retries=0, deadline=_deadline)["entities"][q]
            except Exception:  # noqa: BLE001
                pass
        data = {"entities": ents}
    for q, ent in data.get("entities", {}).items():
        if "id" not in ent:
            continue
        out[q] = ent
        (cache_dir / f"{q}.json").write_text(json.dumps(ent, ensure_ascii=False), encoding="utf-8")
    return out


def wd_entity(qid: str, proxy: str | None) -> dict:
    ents = wd_entities([qid], proxy)
    if qid not in ents:
        raise RuntimeError(f"Wikidata returned no entity for {qid}")
    return ents[qid]


def label_of(ent: dict, langs: tuple[str, ...] = LABELS) -> str:
    for lang in langs:
        v = ent.get("labels", {}).get(lang, {}).get("value")
        if v:
            return v
    return ent.get("id", "")


def claim_values(ent: dict, prop: str) -> list:
    out = []
    for c in ent.get("claims", {}).get(prop, []):
        snak = c.get("mainsnak", {})
        if snak.get("snaktype") == "value":
            out.append(snak.get("datavalue", {}).get("value"))
    return out


def year_of(ent: dict) -> int | None:
    years = []
    for v in claim_values(ent, "P577"):
        if isinstance(v, dict) and isinstance(v.get("time"), str):
            m = re.match(r"[+-]?(\d{4})", v["time"])
            if m:
                years.append(int(m.group(1)))
    return min(years) if years else None


def coords_of(ent: dict) -> tuple[float, float] | None:
    for v in claim_values(ent, "P625"):
        if isinstance(v, dict) and v.get("latitude") is not None:
            return float(v["latitude"]), float(v["longitude"])
    return None


def wikidata_facts(qid: str, proxy: str | None) -> dict | None:
    """Structured facts for one film; None when Wikidata is unreachable or the budget is spent."""
    try:
        ent = wd_entity(qid, proxy)
    except Exception as e:  # noqa: BLE001
        print(f"  wikidata {qid} unavailable: {e}", file=sys.stderr)
        return None

    def ids(prop: str) -> list[str]:
        return [v["id"] for v in claim_values(ent, prop) if isinstance(v, dict) and v.get("id")]

    wanted = (ids("P57")[:6] + ids("P161")[:8] + ids("P272")[:6] + ids("P462")[:4] + ids("P915")[:12]
              + ids("P840")[:12])
    refs: dict[str, dict] = {}
    if wanted:
        try:
            refs = wd_entities(wanted, proxy)
        except Exception as e:  # noqa: BLE001
            print(f"  wikidata labels unavailable: {e}", file=sys.stderr)

    def names_for(prop: str, with_coords: bool = False, limit: int = 12) -> list[dict]:
        out = []
        for q in ids(prop)[:limit]:
            ref = refs.get(q, {})
            en_langs = ("en", "mul", *LABELS)
            item = {"qid": q, "name": label_of(ref) if ref else q,
                    "name_en": label_of(ref, en_langs) if ref else q}
            c = coords_of(ref) if ref else None
            if with_coords and c:
                item["coords"] = [round(c[0], 5), round(c[1], 5)]
            out.append(item)
        return out

    def quantity(prop: str):
        for v in claim_values(ent, prop):
            if isinstance(v, dict) and v.get("amount"):
                try:
                    return float(v["amount"])
                except (TypeError, ValueError):
                    return None
        return None

    def string(prop: str) -> str | None:
        return next((v for v in claim_values(ent, prop) if isinstance(v, str)), None)

    types = [v.get("id") for v in claim_values(ent, "P31") if isinstance(v, dict)]
    sitelinks = {k: v.get("title") for k, v in ent.get("sitelinks", {}).items()}
    return {
        "qid": qid,
        "types": types,
        "is_film_type": bool(set(types) & FILM_TYPES),
        "title": label_of(ent),
        "titles": {lang: ent["labels"][lang]["value"] for lang in LABELS if ent.get("labels", {}).get(lang)},
        "original_title": next((v.get("text") for v in claim_values(ent, "P1476") if isinstance(v, dict)), None),
        "year": year_of(ent),
        "directors": names_for("P57", limit=6),
        "cast": names_for("P161", limit=8),
        "production_companies": names_for("P272", limit=6),
        "colour": names_for("P462", limit=4),
        "aspect_ratio": quantity("P2061"),
        "duration_min": quantity("P2047"),
        "filming_locations": names_for("P915", with_coords=True),
        "narrative_locations": names_for("P840", with_coords=True),
        "ids": {"imdb": string("P345"), "douban": string("P4529"), "tmdb": string("P4947")},
        "sitelinks": {k: sitelinks[k] for k in ("enwiki", "zhwiki", "zh_yuewiki", "jawiki", "frwiki", "dewiki", "itwiki")
                      if sitelinks.get(k)},
    }


def _merge_filming(primary: dict, companion: dict) -> dict:
    """Merge companion-edition filming sentences into primary, keeping deduplicated keyword matches first."""
    seen = {s["text"] for s in primary["sentences"]}
    merged = list(primary["sentences"])
    for s in companion["sentences"]:
        if s["text"] not in seen:
            seen.add(s["text"])
            merged.append(s)
    merged.sort(key=lambda s: not s["keyword"])
    return {
        **primary,
        "companion_url": companion["url"],
        "filming_sections": list(dict.fromkeys(primary["filming_sections"] + companion["filming_sections"])),
        "sentences": merged[:60],
    }


def cmd_id(args) -> None:
    proxy = args.proxy
    set_budget(args.budget)
    titles = args.title
    pages: dict[tuple[str, str], dict] = {}
    for lang in [x.strip() for x in args.langs.split(",") if x.strip()]:
        # 1) Direct batch lookup including disambiguated film suffixes (one request per edition).
        for p in wiki_pages(expand_titles(titles, lang, args.year), lang, proxy):
            pages[(lang, p["title"])] = p
        # 2) Search only if no page in this edition looks film-like.
        has_film = any(score_page(p, titles, args.year)[0] > 0 for p in pages.values() if p["lang"] == lang)
        if not has_film:
            for t in titles:
                for p in wiki_search(t, lang, proxy):
                    pages.setdefault((lang, p["title"]), p)
    scored = []
    for p in pages.values():
        sc, why = score_page(p, titles, args.year)
        scored.append({"lang": p["lang"], "title": p["title"], "url": p["url"], "qid": p["qid"], "score": sc,
                       "why": why, "lead": p["extract"][:220].replace("\n", " ")})
    scored.sort(key=lambda c: (-c["score"], 0 if c["lang"] == "en" else 1))
    out: dict = {"query": {"titles": titles, "year": args.year, "langs": args.langs},
                 "candidates": scored[:12], "sources": [], "requests": dict(_stats)}

    best_page, facts = None, None
    tried_qids: set[str] = set()
    for c in scored:
        if c["score"] <= 0:
            break
        cand_page = pages[(c["lang"], c["title"])]
        cand_facts = None
        if not args.no_wikidata and cand_page.get("qid") and cand_page["qid"] not in tried_qids:
            tried_qids.add(cand_page["qid"])
            cand_facts = wikidata_facts(cand_page["qid"], proxy)
            if cand_facts and not cand_facts.get("is_film_type"):
                # Keep as fallback only if no genuine film entity exists in scored.
                if best_page is None:
                    best_page, facts = cand_page, cand_facts
                continue
        best_page, facts = cand_page, cand_facts
        break

    if best_page is None:
        out["best"] = None
        out["note"] = ("no Wikipedia candidate reads like a film article; try another spelling, the original-language "
                       "title, or --year")
    else:
        full = wiki_full(best_page["title"], best_page["lang"], proxy)
        best_page = {**best_page, "extract": full or best_page["extract"]}
        w = filming_sentences(best_page)
        sources = [best_page["url"]]
        # Cross-language enrichment: if the winning edition is sparse on filming notes, pull enwiki/zhwiki companion.
        if len(w["sentences"]) < 3 and left() > 15:
            comp_lang = "en" if best_page["lang"] != "en" else "zh"
            comp_title = None
            if facts and (facts.get("sitelinks") or {}).get(f"{comp_lang}wiki"):
                comp_title = facts["sitelinks"][f"{comp_lang}wiki"]
            elif best_page.get("qid"):
                mate = next((p for p in pages.values()
                             if p["lang"] == comp_lang and p.get("qid") == best_page["qid"]), None)
                if mate:
                    comp_title = mate["title"]
            if comp_title:
                comp_text = wiki_full(comp_title, comp_lang, proxy)
                if comp_text:
                    comp_url = f"https://{comp_lang}.wikipedia.org/wiki/{urllib.parse.quote(comp_title.replace(' ', '_'))}"
                    w = _merge_filming(w, filming_sentences({"title": comp_title, "lang": comp_lang,
                                                             "url": comp_url, "extract": comp_text}))
                    sources.append(comp_url)
        if best_page.get("qid"):
            sources.append(f"https://www.wikidata.org/wiki/{best_page['qid']}")
        lead = best_page["extract"][:500]
        m_year = YEAR_RE.search(lead)
        out["best"] = {
            "title": best_page["title"], "lang": best_page["lang"], "url": best_page["url"], "qid": best_page.get("qid"),
            "year": (facts or {}).get("year") or (int(m_year.group(1)) if m_year else None),
            "score": next(c["score"] for c in scored if c["title"] == best_page["title"] and c["lang"] == best_page["lang"]),
            "lead": lead.replace("\n", " "),
            "wikidata": facts,
            "wikidata_status": "ok" if facts else ("skipped" if args.no_wikidata else "unavailable"),
            "wikipedia": w,
        }
        out["sources"] = sources
    out["requests"] = dict(_stats)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print_summary(out, args.out)


def print_summary(out: dict, path: str) -> None:
    print(f"titles tried: {out['query']['titles']}  year: {out['query']['year']}  langs: {out['query']['langs']}")
    for c in out["candidates"][:6]:
        print(f"  {c['score']:>4.1f}  {c['lang']}  {c['title'][:40]:<40} {c.get('qid') or '':<11} [{'; '.join(c['why'])}]")
    b = out.get("best")
    if not b:
        print("no film candidate; " + out.get("note", ""))
        print(f"requests: {out['requests']}")
        print(f"-> {path}")
        return
    print(f"\nbest: {b['title']} ({b['year']}) {b['url']}")
    print(f"  lead: {b['lead'][:200]}")
    f = b.get("wikidata")
    if f:
        print(f"  wikidata: {f['qid']} film-type={f['is_film_type']} directors={', '.join(d['name'] for d in f['directors'])} "
              f"colour={', '.join(c['name'] for c in f['colour'])} aspect={f['aspect_ratio']} ids={f['ids']}")
        for loc in f["filming_locations"]:
            print(f"  filming location (Wikidata P915): {loc['name']} {loc.get('coords') or ''}")
        for loc in f["narrative_locations"]:
            print(f"  story location (Wikidata P840): {loc['name']} {loc.get('coords') or ''}")
    else:
        print(f"  wikidata: {b['wikidata_status']}")
    w = b["wikipedia"]
    print(f"  filming sentences: {len(w['sentences'])} (sections: {', '.join(w['filming_sections']) or 'none'})")
    for s in w["sentences"][:6]:
        print(f"    · [{s['section']}] {s['text'][:220]}")
    print(f"requests: {out['requests']}")
    print(f"-> {path}")


def cmd_search(args) -> None:
    for lang in dict.fromkeys((args.lang, "en")):
        for p in wiki_search(args.title, lang, args.proxy, 8):
            print(f"{lang}  {p['title']:<50} {p.get('qid') or ''}")


def _nearby_query(lat: float, lon: float, radius: float, actors: bool) -> str:
    # Constrain P915 geographically before checking film subclasses. Each date or
    # credit occupies one row, so multiple dates/directors/cast never multiply.
    # The WDQS label service can drop date-only rows with ?person unbound. Bind the film
    # on that branch. Only rows tagged actor/director contribute to a film’s credits.
    cast = 'UNION { ?film wdt:P161 ?person . BIND("actor" AS ?role) }' if actors else ""
    return f"""SELECT ?film ?filmLabel ?loc ?locLabel ?coord ?date ?role ?person ?personLabel ?personEn WHERE {{
  {{
    SELECT DISTINCT ?film ?loc ?coord ?dist WHERE {{
      hint:Query hint:optimizer "None" .
      SERVICE wikibase:around {{
        ?loc wdt:P625 ?coord .
        bd:serviceParam wikibase:center "Point({lon} {lat})"^^geo:wktLiteral .
        bd:serviceParam wikibase:radius "{radius}" .
        bd:serviceParam wikibase:distance ?dist .
      }}
      ?film wdt:P915 ?loc .
      FILTER EXISTS {{ ?film wdt:P31/wdt:P279* wd:Q11424 . hint:Prior hint:gearing "forward" . }}
    }} ORDER BY ?dist ?film ?loc LIMIT 500
  }}
  OPTIONAL {{
    {{ ?film wdt:P57 ?person . BIND("director" AS ?role) }}
    {cast}
    UNION {{ ?film wdt:P577 ?date . BIND(?film AS ?person) }}
  }}
  SERVICE wikibase:label {{
    bd:serviceParam wikibase:language "zh-hans,zh,zh-hant,en,mul" .
    ?film rdfs:label ?filmLabel .
    ?loc rdfs:label ?locLabel .
    ?person rdfs:label ?personLabel .
  }}
  SERVICE wikibase:label {{
    bd:serviceParam wikibase:language "en,mul" .
    ?person rdfs:label ?personEn .
  }}
}}"""


def _nearby_rows(bindings: list[dict], centre: tuple[float, float], radius: float,
                 director: str, actor: str) -> list[dict]:
    import geo

    pairs = {}
    for row in bindings:
        if not isinstance(row, dict):
            continue
        fields = {k: v["value"] for k, v in row.items() if isinstance(v, dict) and isinstance(v.get("value"), str)}
        film = fields.get("film", "").rsplit("/", 1)[-1]
        loc = fields.get("loc", "").rsplit("/", 1)[-1]
        point = re.fullmatch(r"Point\(\s*(\S+)\s+(\S+)\s*\)", fields.get("coord", ""), re.I)
        if not point or not all(re.fullmatch(r"Q\d+", q) for q in (film, loc)):
            continue
        try:
            lat, lon = _vendor.parse_latlon(f"{point[2]},{point[1]}")
        except ValueError:
            continue
        dist = geo.distance(centre, (lat, lon))
        if dist > radius * 1000:
            continue
        item = pairs.setdefault((film, loc), {
            "film_qid": film, "title": fields.get("filmLabel", "") or film, "year": None, "directors": [], "actors": [],
            "place_qid": loc, "place": fields.get("locLabel", "") or loc, "distance_m": math.inf,
            "source": f"https://www.wikidata.org/wiki/{film}#P915", "verified": False,
        })
        if dist < item["distance_m"]:
            item.update(lat=lat, lon=lon, distance_m=dist)
        year = re.match(r"[+-]?(\d{4})", fields.get("date", ""))
        if year:
            item["year"] = min(item["year"] or 9999, int(year[1]))
        role = fields.get("role", "")
        if role in ("director", "actor"):
            needle = director if role == "director" else actor
            names = [fields.get("personLabel", ""), fields.get("personEn", "")]
            name = next((n for n in names if n and needle in n.casefold()), names[0] or names[1])
            if name and name not in item[role + "s"]:
                item[role + "s"].append(name)
    return sorted(pairs.values(), key=lambda c: (c["distance_m"], c["film_qid"], c["place_qid"]))


def films_at(lat: float, lon: float, radius: float, *, director: str | None = None, actor: str | None = None,
             year_from: int | None = None, year_to: int | None = None, limit: int = 200, proxy: str | None = None,
             budget: float = 30, with_actors: bool = False) -> dict:
    """Look up nearby Wikidata P915 leads. Radius is in km, distances in metres, coordinates WGS84.

    Apply inclusive filters to the nearest 500 pairs. Cast is fetched only for actor or with_actors.
    status distinguishes an empty result from a lookup failure (unavailable).
    """
    lat, lon = _vendor.parse_latlon(f"{lat},{lon}")
    if not (math.isfinite(radius) and radius > 0 and math.isfinite(budget) and budget > 0):
        raise ValueError("radius and budget must be positive finite numbers")
    if not isinstance(limit, int) or not 1 <= limit <= 500:
        raise ValueError("limit must be between 1 and 500")
    if year_from is not None and year_to is not None and year_from > year_to:
        raise ValueError("year-from must be <= year-to")
    director, actor = (director or "").strip().casefold(), (actor or "").strip().casefold()
    q = _nearby_query(lat, lon, radius, with_actors or bool(actor))
    url = f"{SPARQL}?format=json&query={urllib.parse.quote(q)}"
    out = {"at": [lat, lon], "radius_km": radius, "films": [], "candidates": [],
           "source": "https://query.wikidata.org/", "status": "unavailable",
           "note": "Wikidata P915 leads require verification. Coordinates refer to places, sometimes whole cities. "
                   "Coverage is sparse. Filters search up to 500 nearby film/place pairs."}
    try:
        data = _vendor.http_json(url, proxy, timeout=budget, deadline=time.monotonic() + budget, retries=0,
                                 headers={**WIKI_HEADERS, "Accept": "application/sparql-results+json"})
        bindings = data["results"]["bindings"]
        if not isinstance(bindings, list):
            raise ValueError("malformed WDQS response")
    except (RuntimeError, OSError, ValueError, KeyError, TypeError) as exc:
        out["note"] = f"Wikidata query unavailable ({type(exc).__name__}). Try a smaller radius or retry later."
        return out

    films: dict[str, dict] = {}
    for c in _nearby_rows(bindings, (lat, lon), radius, director, actor):
        if (director and not any(director in d.casefold() for d in c["directors"])) or (
                actor and not any(actor in a.casefold() for a in c["actors"])):
            continue
        year = c["year"]
        if year_from is not None and (year is None or year < year_from):
            continue
        if year_to is not None and (year is None or year > year_to):
            continue
        c["distance_m"] = round(c["distance_m"], 1)
        out["candidates"].append(c)
        qid = c["film_qid"]
        f = films.setdefault(qid, {"qid": qid, "title": c["title"], "year": year, "places": []})
        if c["place"] not in f["places"]:
            f["places"].append(c["place"])
        if len(out["candidates"]) >= limit:
            break
    out["films"] = sorted(films.values(), key=lambda f: f["year"] or 0)
    out["status"] = "ok" if films else "empty"
    return out


def cmd_films_at(args) -> None:
    try:
        out = films_at(*_vendor.parse_latlon(args.at), args.radius, director=args.director, actor=args.actor,
                       year_from=args.year_from, year_to=args.year_to, limit=args.limit, proxy=args.proxy,
                       budget=args.budget, with_actors=args.with_actors)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(out['candidates'])} unverified filming leads within {args.radius} km of {args.at} ({out['status']})")
    print(out["note"])
    for c in out["candidates"][:40]:
        print(f"  {c['distance_m']:>7.0f} m  {c['year'] or '?':<6} {c['title'][:44]:<44} {c['place'][:60]}")
    print(f"-> {args.out}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--proxy", default=None, help=_vendor.PROXY_HELP)
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("id")
    i.add_argument("--title", action="append", required=True, help="candidate title, repeatable (Chinese, original, English)")
    i.add_argument("--year", type=int)
    i.add_argument("--out", required=True)
    i.add_argument("--no-wikidata", action="store_true", help="Wikipedia only")
    i.add_argument("--langs", default="zh,en", help="Wikipedia language editions to search, comma-separated")
    i.add_argument("--budget", type=float, default=240, help="wall-clock seconds for the whole lookup")
    s = sub.add_parser("search")
    s.add_argument("--title", required=True)
    s.add_argument("--lang", default="zh")
    f = sub.add_parser("films-at")
    f.add_argument("--at", required=True, help="lat,lon")
    f.add_argument("--radius", type=float, default=1.5, help="km")
    f.add_argument("--director", help="director name substring (Chinese or English)")
    f.add_argument("--actor", help="cast member name substring (Chinese or English)")
    f.add_argument("--with-actors", action="store_true", help="include cast even without --actor")
    f.add_argument("--year-from", type=int, help="earliest release year, inclusive")
    f.add_argument("--year-to", type=int, help="latest release year, inclusive")
    f.add_argument("--limit", type=int, default=200, help="maximum film/place pairs (1–500)")
    f.add_argument("--budget", type=float, default=30, help="query time budget in seconds")
    f.add_argument("--out", required=True)
    args = ap.parse_args(_vendor.neg_coords(sys.argv[1:]))
    {"id": cmd_id, "search": cmd_search, "films-at": cmd_films_at}[args.cmd](args)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    main()
