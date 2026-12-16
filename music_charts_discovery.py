#!/usr/bin/env python3
"""Nachtfragment Music Charts discovery.

Collects public editorial pages, linked artist Bandcamp releases, public search results and Google News RSS.
No API key, account or paid search service is required. Clearly verified, dated releases may be
automatically approved and published to the Top 50 under the strict source/genre/date checks below.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit, parse_qsl, urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
CHART_FILE = ROOT / "data" / "music-charts.json"
OUTPUT_FILE = ROOT / "data" / "music-chart-candidates.json"
ARTISTS_FILE = ROOT / "data" / "artists.json"
MAX_ARTIST_RESULTS = 4
MAX_ARTIST_ARTICLES = 4
UA = "Mozilla/5.0 (compatible; Nachtfragment-MusicCharts/1.0; +https://nachtfragment.de)"
MAX_BYTES = 2_000_000
MAX_ARTICLES_PER_SOURCE = 35
DAYS_BACK = 45
TODAY = date.today()

SOURCES = [
    {"name": "Side-Line", "url": "https://www.side-line.com/", "kind": "editorial"},
    {"name": "Post-Punk.com – New Releases", "url": "https://post-punk.com/category/new-releases/", "kind": "editorial"},
    {"name": "Post-Punk.com – Singles", "url": "https://post-punk.com/category/new-releases/singles/", "kind": "editorial"},
    {"name": "ReGen Magazine", "url": "https://regenmag.com/", "kind": "editorial"},
    {"name": "IDIEY OUDIE", "url": "https://www.idieyoudie.com/", "kind": "editorial"},
    {"name": "Brutal Resonance", "url": "https://www.brutalresonance.com/", "kind": "editorial"},
    {"name": "Obscure Sound", "url": "https://www.obscuresound.com/", "kind": "editorial"},
    {"name": "Dais Records", "url": "https://daisrecords.com/collections/all", "kind": "editorial"},
    {"name": "Dark Entries Records", "url": "https://darkentriesrecords.com/collections/all", "kind": "editorial"},
    {"name": "Manic Depression Records", "url": "https://manicdepressionrecords.com/", "kind": "editorial"},
    {"name": "Mannequin Records", "url": "https://mannequinrecords.com/", "kind": "editorial"},
    {"name": "Cold Transmission – News", "url": "https://www.coldtransmission.com/NEWS/", "kind": "editorial"},
    {"name": "Chain D.L.K. – Releases", "url": "https://chaindlk.com/category/news/releases/", "kind": "editorial"},
    {"name": "Sounds and Shadows", "url": "https://soundsandshadows.com/", "kind": "editorial"},
    {"name": "Bandcamp – Icy Cold Records", "url": "https://icycoldrecords.bandcamp.com/", "kind": "bandcamp"},
    {"name": "Bandcamp – Young & Cold Records", "url": "https://youngandcoldrecords.bandcamp.com/", "kind": "bandcamp"},
    {"name": "Bandcamp – Metropolis Records", "url": "https://metropolisrecords.bandcamp.com/", "kind": "bandcamp"},
    {"name": "Bandcamp – Darkwave", "url": "https://bandcamp.com/tag/darkwave?tab=all_releases&s=newest", "kind": "bandcamp"},
    {"name": "Bandcamp – Post-Punk", "url": "https://bandcamp.com/tag/post-punk?tab=all_releases&s=newest", "kind": "bandcamp"},
    {"name": "Bandcamp – Coldwave", "url": "https://bandcamp.com/tag/coldwave?tab=all_releases&s=newest", "kind": "bandcamp"},
    {"name": "Bandcamp – EBM", "url": "https://bandcamp.com/tag/ebm?tab=all_releases&s=newest", "kind": "bandcamp"},
    {"name": "Bandcamp – Industrial", "url": "https://bandcamp.com/tag/industrial?tab=all_releases&s=newest", "kind": "bandcamp"},
    {"name": "Bandcamp – Minimal Synth", "url": "https://bandcamp.com/tag/minimal-synth?tab=all_releases&s=newest", "kind": "bandcamp"},
    {"name": "Bandcamp – Deathrock", "url": "https://bandcamp.com/tag/deathrock?tab=all_releases&s=newest", "kind": "bandcamp"},
    {"name": "Bandcamp – Gothic Rock", "url": "https://bandcamp.com/tag/gothic-rock?tab=all_releases&s=newest", "kind": "bandcamp"},
    {"name": "Bandcamp – Dark Electro", "url": "https://bandcamp.com/tag/dark-electro?tab=all_releases&s=newest", "kind": "bandcamp"},
    {"name": "Detriti Records", "url": "https://detritirecords.bandcamp.com/", "kind": "bandcamp"},
    {"name": "Dark Entries Records", "url": "https://darkentriesrecords.bandcamp.com/", "kind": "bandcamp"},
    {"name": "Mannequin Records", "url": "https://mannequinrecords.bandcamp.com/", "kind": "bandcamp"},
]

GENRES = {
    "Darkwave": r"darkwave|dark wave",
    "Post-Punk": r"post.?punk",
    "Coldwave": r"coldwave|cold wave",
    "Gothic Rock": r"gothic rock|goth rock",
    "EBM": r"\bebm\b|electronic body music",
    "Industrial": r"industrial|power electronics",
    "Dark Electro": r"dark electro|aggrotech",
    "Dark Synth": r"dark synth|darksynth",
    "Synthpop": r"synth.?pop",
    "Minimal Synth": r"minimal synth|minimal wave",
    "Deathrock": r"deathrock|death rock",
    "Dark Pop": r"dark pop",
    "Ethereal": r"ethereal wave|ethereal",
    "Neofolk": r"neofolk|dark folk",
}
RELEASE_WORDS = re.compile(
    r"\b(releases?|released|out now|out today|available now|shares? (?:a |the )?(?:new )?(?:single|track)|"
    r"new single|new track|new album|new ep|debut single|debut ep|debut album|album streaming|"
    r"premieres? (?:a |the )?(?:new )?(?:single|track)|unveils? (?:a |the )?(?:new )?(?:single|track))\b",
    re.I,
)
REISSUE_WORDS = re.compile(r"\b(reissue|re-issue|re-release|rerelease|remaster|remastered|anniversary edition|compilation)\b", re.I)
FUTURE_ANNOUNCEMENT = re.compile(r"\b(announces?|announced|due out|scheduled for|will release|to be released|coming on)\b", re.I)
DATE_PATTERNS = [
    re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})\b"),
    re.compile(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}),?\s+(20\d{2})\b", re.I),
    re.compile(r"\b(\d{1,2})\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+(20\d{2})\b", re.I),
    re.compile(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})\b", re.I),
    re.compile(r"\b(\d{1,2})\s+(January|February|March|April|May|June|July|August|September|October|November|December)\b", re.I),
]
MONTHS = {m.lower(): i for i, m in enumerate(
    ["", "January", "February", "March", "April", "May", "June",
     "July", "August", "September", "October", "November", "December"]) if m}

def clean_url(url: str) -> str:
    try:
        p = urlsplit(html.unescape(str(url or "")).strip())
        if p.scheme not in ("http", "https") or not p.netloc:
            return ""
        query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
                 if not k.lower().startswith("utm_") and k.lower() not in {"fbclid", "gclid"}]
        return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path or "/", urlencode(query), ""))
    except Exception:
        return ""

def fetch(url: str, timeout: int = 20) -> tuple[str, str]:
    req = Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5"})
    with urlopen(req, timeout=timeout) as response:
        content_type = (response.headers.get("Content-Type") or "").lower()
        body = response.read(MAX_BYTES).decode("utf-8", "replace")
        return response.geturl(), body if ("html" in content_type or not content_type) else ""

class PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.meta = {}
        self._anchor = None
        self._title = False
        self.title = []
        self.text = []
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag.lower() == "a" and a.get("href"):
            self._anchor = {"href": a["href"], "text": []}
        if tag.lower() == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if key and a.get("content"):
                self.meta[key] = a["content"]
        if tag.lower() == "title":
            self._title = True
    def handle_data(self, data):
        value = " ".join(data.split())
        if not value:
            return
        self.text.append(value)
        if self._anchor is not None:
            self._anchor["text"].append(value)
        if self._title:
            self.title.append(value)
    def handle_endtag(self, tag):
        if tag.lower() == "a" and self._anchor is not None:
            item = self._anchor
            item["text"] = " ".join(item["text"]).strip()
            self.links.append(item)
            self._anchor = None
        if tag.lower() == "title":
            self._title = False


class BingResultsParser(HTMLParser):
    """Extract external organic result links from Bing's public HTML results."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_result = 0
        self.anchor = None
        self.results = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag.lower() == "li" and "b_algo" in (attrs.get("class") or "").split():
            self.in_result += 1
        elif self.in_result and tag.lower() == "a" and attrs.get("href"):
            self.anchor = {"href": attrs["href"], "text": []}

    def handle_data(self, data):
        if self.anchor is not None:
            value = " ".join(data.split())
            if value:
                self.anchor["text"].append(value)

    def handle_endtag(self, tag):
        if tag.lower() == "a" and self.anchor is not None:
            item = self.anchor
            item["text"] = " ".join(item["text"]).strip()
            self.results.append(item)
            self.anchor = None
        elif tag.lower() == "li" and self.in_result:
            self.in_result -= 1


class DuckDuckGoResultsParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.results = []
        self.anchor = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        if tag.lower() == "a" and attrs.get("href") and ("result__a" in classes or "result-link" in classes):
            self.anchor = {"href": attrs["href"], "text": []}

    def handle_data(self, data):
        if self.anchor is not None:
            value = " ".join(data.split())
            if value:
                self.anchor["text"].append(value)

    def handle_endtag(self, tag):
        if tag.lower() == "a" and self.anchor is not None:
            item = self.anchor
            item["text"] = " ".join(item["text"]).strip()
            self.results.append(item)
            self.anchor = None

def normalize_search_links(raw_links, base_url, blocked_hosts):
    results, seen = [], set()
    for link in raw_links:
        target = clean_url(urljoin(base_url, link.get("href", "")))
        host = urlsplit(target).netloc.lower()
        if not target or not host or any(host == d or host.endswith("." + d) for d in blocked_hosts):
            continue
        if target in seen:
            continue
        seen.add(target)
        results.append({"url": target, "title": link.get("text", "")})
        if len(results) >= MAX_ARTIST_RESULTS:
            break
    return results

def duckduckgo_artist_links(artist_name):
    query = f'"{artist_name}" (new single OR new album OR new EP OR Bandcamp OR released)'
    url = "https://html.duckduckgo.com/html/?" + urlencode({"q": query})
    final_url, body = fetch(url, timeout=15)
    if not body:
        return []
    parser = DuckDuckGoResultsParser()
    parser.feed(body)
    return normalize_search_links(parser.results, final_url, (
        "duckduckgo.com", "google.com", "facebook.com", "instagram.com",
        "tiktok.com", "youtube.com", "spotify.com", "music.apple.com"
    ))

def google_news_artist_links(artist_name):
    # Avoid genre conjunctions: they hide legitimate releases and smaller DIY acts.
    query = f'"{artist_name}" (single OR album OR EP OR release OR Bandcamp OR track)'
    url = "https://news.google.com/rss/search?" + urlencode({
        "q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"
    })
    request = Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml,application/xml,text/xml"})
    with urlopen(request, timeout=15) as response:
        body = response.read(MAX_BYTES).decode("utf-8", "replace")
        final_url = response.geturl()
    root = ET.fromstring(body)
    raw = []
    for item in root.findall(".//item")[:8]:
        raw.append({"href": (item.findtext("link") or "").strip(),
                    "text": (item.findtext("title") or "").strip()})
    # Google News RSS links are redirect URLs on news.google.com. Keep them:
    # urllib follows the redirect to the original publisher when parse_article fetches them.
    return normalize_search_links(raw, final_url, (
        "facebook.com", "instagram.com", "tiktok.com", "youtube.com",
        "spotify.com", "music.apple.com"
    ))

def bing_artist_links(artist_name):
    query = f'"{artist_name}" ("new single" OR "new album" OR "new EP" OR "out now" OR "released")'
    url = "https://www.bing.com/search?" + urlencode({"q": query, "count": 8, "setlang": "en"})
    final_url, body = fetch(url, timeout=15)
    if not body:
        return []
    parser = BingResultsParser()
    parser.feed(body)
    return normalize_search_links(parser.results, final_url, (
        "bing.com", "google.com", "facebook.com", "instagram.com",
        "tiktok.com", "youtube.com", "spotify.com", "music.apple.com"
    ))

def bing_news_artist_links(artist_name):
    """Use Bing News RSS as a separate feed; unlike HTML search it needs no page parser."""
    query = f'"{artist_name}" (single OR album OR EP OR release OR track)'
    url = "https://www.bing.com/news/search?" + urlencode({"q": query, "format": "rss", "setlang": "en"})
    request = Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml,application/xml,text/xml"})
    with urlopen(request, timeout=15) as response:
        body = response.read(MAX_BYTES).decode("utf-8", "replace")
        final_url = response.geturl()
    root = ET.fromstring(body)
    raw = []
    for item in root.findall(".//item")[:10]:
        raw.append({
            "href": (item.findtext("link") or "").strip(),
            "text": (item.findtext("title") or "").strip(),
        })
    return normalize_search_links(raw, final_url, (
        "facebook.com", "instagram.com", "tiktok.com", "youtube.com",
        "spotify.com", "music.apple.com"
    ))


def artist_search_sources(artist_name):
    providers = [
        ("Google News", google_news_artist_links),
        ("Bing News RSS", bing_news_artist_links),
        ("Bing", bing_artist_links),
    ]
    combined, status, seen = [], [], set()
    for provider_name, provider in providers:
        try:
            links = provider(artist_name)
            added = 0
            for link in links:
                if link["url"] not in seen:
                    seen.add(link["url"])
                    combined.append({**link, "provider": provider_name})
                    added += 1
            status.append({"provider": provider_name, "results": len(links), "unique_results": added, "status": "ok"})
        except Exception as exc:
            status.append({"provider": provider_name, "status": "error", "error": type(exc).__name__})
            print("ARTIST_PROVIDER_ERROR", artist_name, provider_name, type(exc).__name__, str(exc)[:120])
        time.sleep(0.2)
    return combined[:MAX_ARTIST_ARTICLES], status

def extract_date(text: str) -> str:
    text = html.unescape(text or "")
    for pattern in DATE_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        try:
            if pattern is DATE_PATTERNS[0]:
                d = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
            elif pattern is DATE_PATTERNS[1]:
                d = date(int(match.group(3)), MONTHS[match.group(1).lower()], int(match.group(2)))
            elif pattern is DATE_PATTERNS[2]:
                d = date(int(match.group(3)), MONTHS[match.group(2).lower()], int(match.group(1)))
            elif pattern is DATE_PATTERNS[3]:
                d = date(TODAY.year, MONTHS[match.group(1).lower()], int(match.group(2)))
            else:
                d = date(TODAY.year, MONTHS[match.group(2).lower()], int(match.group(1)))
            if d > TODAY + timedelta(days=3):
                d = date(d.year - 1, d.month, d.day)
            return d.isoformat()
        except ValueError:
            continue
    return ""

def genre_tags(text: str) -> list[str]:
    return [genre for genre, pattern in GENRES.items() if re.search(pattern, text or "", re.I)]

def guess_artist(headline: str) -> str:
    value = re.sub(r"\s+", " ", html.unescape(headline)).strip(" –—-")
    patterns = [
        r"^(.+?)\s+(?:releases?|shares?|unveils?|premieres?)\s+",
        r"^(.+?)\s+returns? with\s+",
        r"^(.+?)\s+(?:release|share|unveil)\s+",
        r"^(?:.*?\b(?:artist|duo|band|outfit|project|act)\s+)(.+?)\s+(?:finds?|explores?|examines?|confronts?|holds?|pushes?|asks?|faces?|returns?)\b",
    ]
    for pattern in patterns:
        match = re.search(pattern, value, re.I)
        if match:
            guess = match.group(1).strip(" –—-")
            guess = re.sub(r"^(?:mighty\s+)?(?:darkwave\s+|post[- ]?punk\s+|gothic\s+|industrial\s+)?(?:duo|trio|quartet|band|project|act|outfit)\s+", "", guess, flags=re.I)
            if len(guess) > 1 and len(guess) < 100:
                return guess
    return ""

def normalized_artist_text(value: str) -> str:
    """Normalize artist names for robust matching across punctuation and spacing."""
    return re.sub(r"[^a-z0-9]+", "", html.unescape(str(value or "")).casefold())


def guess_release(headline: str) -> str:
    match = re.search(r"[“\"'](.+)[”\"']", html.unescape(headline))
    return match.group(1).strip() if match else ""

def parse_article(url: str, publisher: str, source_kind: str, expected_artist: str = "", artist_page_url: str = "") -> dict | None:
    try:
        final_url, body = fetch(url)
    except Exception as exc:
        print("ARTICLE_ERROR", url, type(exc).__name__)
        return None
    if not body:
        return None
    page = PageParser()
    page.feed(body)
    headline = (page.meta.get("og:title") or " ".join(page.title)).strip()
    headline = re.sub(r"\s*[|–-]\s*(Side-Line|Post-Punk\.com|ReGen Magazine).*?$", "", headline, flags=re.I).strip()
    content = " ".join(page.text)
    combined = headline + " " + content[:12000]
    tags = genre_tags(combined)
    if not tags or not RELEASE_WORDS.search(headline + " " + content[:4500]):
        return None
    # Video-only coverage and interviews are not chart releases.
    if re.search(r"\b(interview|conversation|talks? to)\b", headline, re.I):
        return None
    if re.search(r"\bvideo\b", headline, re.I) and not re.search(r"\b(single|track|song|album|ep)\b", headline, re.I):
        return None
    if re.search(r"\b(signs? to|signing to|record deal)\b", headline, re.I):
        return None
    if REISSUE_WORDS.search(headline):
        return None
    if FUTURE_ANNOUNCEMENT.search(headline) and not re.search(r"\b(released|out now|available now|premieres?|shares? (?:a |the )?(?:new )?single)\b", headline, re.I):
        return None

    article_date = (page.meta.get("article:published_time") or page.meta.get("date") or
                    page.meta.get("pubdate") or "")
    article_date = article_date[:10] if re.match(r"20\d{2}-\d{2}-\d{2}", article_date) else extract_date(content[:1800])
    if article_date:
        try:
            d = date.fromisoformat(article_date)
            if d < TODAY - timedelta(days=DAYS_BACK) or d > TODAY + timedelta(days=3):
                return None
        except ValueError:
            article_date = ""

    release_date = ""
    release_match = re.search(
        r"\b(?:released|release|out|available)\b.{0,260}?\b(?:on\s+)?((?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2}(?:,?\s+20\d{2})?|\d{1,2}\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)(?:\s+20\d{2})?|20\d{2}-\d{2}-\d{2})",
        content[:9000], re.I | re.S)
    if release_match:
        release_date = extract_date(release_match.group(1))
    if expected_artist:
        if normalized_artist_text(expected_artist) not in normalized_artist_text(combined):
            return None
        artist = expected_artist
    else:
        artist = guess_artist(headline)
    release = guess_release(headline)
    if not artist or not release:
        return None
    external_links = []
    artist_bandcamp_url = ""
    for link in page.links:
        target = clean_url(urljoin(final_url, link.get("href", "")))
        host = urlsplit(target).netloc.lower()
        path = urlsplit(target).path.lower()
        if not target:
            continue
        if "bandcamp.com" in host:
            if host != "sidelinemag.bandcamp.com" and not artist_bandcamp_url:
                artist_bandcamp_url = target
            if host != "sidelinemag.bandcamp.com" and path != "/" and re.search(r"/(track|album)/", path):
                external_links.append(target)
        elif any(domain in host for domain in ("spotify.com", "music.apple.com", "soundcloud.com")):
            if re.search(r"/(track|album)/", path) or "music.apple.com" in host:
                external_links.append(target)
    primary_release_url = next((u for u in external_links if "bandcamp.com" in urlsplit(u).netloc.lower()), "")
    if not primary_release_url and external_links:
        primary_release_url = external_links[0]
    artwork = page.meta.get("og:image", "")
    key = hashlib.sha256((clean_url(final_url) or url).encode()).hexdigest()[:16]
    candidate = {
        "id": key,
        "artist_guess": artist,
        "release_title_guess": release,
        "headline": headline,
        "genre_tags": tags,
        "release_date": release_date,
        "article_date": article_date,
        "format_guess": "Single / Track" if re.search(r"single|track|song", headline, re.I) else "EP / Album / unklar",
        "publisher": publisher,
        "source_url": clean_url(final_url) or clean_url(url),
        "primary_release_url": primary_release_url,
        "artist_bandcamp_url": artist_bandcamp_url,
        "external_release_links": external_links[:8],
        "artwork": clean_url(artwork),
        "status": "needs_editorial_review",
        "verification_note": "Artikel gefunden; Release-Datum und genaue Artist-/Titel-Zuordnung vor Chartaufnahme prüfen."
    }
    if expected_artist:
        candidate["nachtfragment_artist"] = True
        candidate["nachtfragment_artist_url"] = artist_page_url
    return candidate

def bandcamp_candidates(page_url: str, publisher: str, expected_artist: str = "", artist_page_url: str = "", profile_genres: list[str] | None = None) -> list[dict]:
    """Collect direct Bandcamp release links and enrich them from each release page."""
    try:
        final_url, body = fetch(page_url)
    except Exception as exc:
        print("SOURCE_ERROR", page_url, type(exc).__name__)
        return []
    if not body:
        return []
    parser = PageParser()
    parser.feed(body)
    out = []
    seen = set()
    release_links = list(parser.links)
    # A Nachtfragment artist page may link straight to an album/track rather
    # than to the artist's Bandcamp landing page; inspect that URL itself too.
    page_path = urlsplit(final_url).path.lower()
    if re.search(r"/(album|track)/", page_path):
        release_links.insert(0, {"href": final_url, "text": ""})
    for link in release_links:
        target = clean_url(urljoin(final_url, link["href"]))
        parsed = urlsplit(target)
        host = parsed.netloc.lower()
        path = parsed.path.strip("/")
        if not host.endswith(".bandcamp.com") or not (path.endswith("/album") or path.endswith("/track") or "/album/" in path or "/track/" in path):
            continue
        if target in seen:
            continue
        seen.add(target)
        try:
            release_url, release_body = fetch(target, timeout=15)
        except Exception as exc:
            print("BANDCAMP_RELEASE_ERROR", target, type(exc).__name__)
            continue
        if not release_body:
            continue
        detail = PageParser()
        detail.feed(release_body)
        title_meta = html.unescape((detail.meta.get("og:title") or " ".join(detail.title)).strip())
        # Bandcamp usually formats metadata as "Release, by Artist".
        title = title_meta.split(", by ", 1)[0].strip() if ", by " in title_meta else (link["text"] or title_meta).strip()
        content = " ".join(detail.text)
        release_date = extract_date(content[:12000])
        if not release_date:
            date_meta = detail.meta.get("date") or detail.meta.get("release_date") or detail.meta.get("music:release_date") or ""
            release_date = extract_date(date_meta)
        tags = list(dict.fromkeys((profile_genres or []) + genre_tags(title_meta + " " + content[:5000] + " " + publisher)))
        artist_name = expected_artist
        if not artist_name:
            by_match = re.search(r",\\s*by\\s+(.+)$", title_meta, re.I)
            artist_name = by_match.group(1).strip() if by_match else ""
        if not artist_name or not title:
            continue
        if REISSUE_WORDS.search(title_meta + " " + content[:2500]):
            continue
        key = hashlib.sha256((clean_url(release_url) or target).encode()).hexdigest()[:16]
        item = {
            "id": key,
            "artist_guess": artist_name,
            "release_title_guess": title,
            "headline": title_meta or title,
            "genre_tags": tags,
            "release_date": release_date,
            "article_date": "",
            "format_guess": "Album" if "/album/" in parsed.path.lower() else "Single / Track",
            "publisher": publisher,
            "source_url": clean_url(release_url) or target,
            "primary_release_url": clean_url(release_url) or target,
            "artist_bandcamp_url": clean_url(page_url),
            "artwork": clean_url(detail.meta.get("og:image", "")),
            "status": "needs_editorial_review",
            "verification_note": "Bandcamp-Release-Seite direkt vom verknüpften Künstlerprofil ausgelesen; Veröffentlichungsdatum und Genre anhand der Release-Seite ermittelt."
        }
        if expected_artist and artist_page_url:
            item["nachtfragment_artist"] = True
            item["nachtfragment_artist_url"] = artist_page_url
            item["artist_identity_verified_by"] = "Bandcamp-Profil ist auf der Nachtfragment-Künstlerseite verlinkt."
        out.append(item)
    return out

def load_existing_chart_ids() -> set[str]:
    try:
        data = json.loads(CHART_FILE.read_text(encoding="utf-8"))
        return {
            (str(row.get("artist", "")).strip().casefold() + "|" +
             str(row.get("title", "")).strip().casefold())
            for row in data.get("tracks", []) if isinstance(row, dict)
        }
    except Exception:
        return set()


def load_nachtfragment_artists() -> list[dict]:
    """Load the current, maintained Nachtfragment artist directory."""
    try:
        data = json.loads(ARTISTS_FILE.read_text(encoding="utf-8"))
        artists = data.get("artists", [])
        if not isinstance(artists, list):
            raise ValueError("artists must be a list")
        clean = []
        seen = set()
        for item in artists:
            if not isinstance(item, dict):
                continue
            name = re.sub(r"\s+", " ", str(item.get("name", "")).strip())
            page = clean_url(item.get("nachtfragment_url", ""))
            key = name.casefold()
            if name and page and key not in seen:
                clean.append({"name": name, "url": page})
                seen.add(key)
        return clean
    except Exception as exc:
        print("ARTIST_DIRECTORY_ERROR", type(exc).__name__, str(exc)[:180])
        return []



def discover_artist_bandcamp(artist: dict) -> tuple[list[dict], list[str], str]:
    """Follow Bandcamp links published on the artist's own Nachtfragment profile."""
    try:
        profile_url, body = fetch(artist["url"], timeout=15)
        if not body:
            return [], [], "profile_unavailable"
        parser = PageParser()
        parser.feed(body)
        profile_genres = genre_tags(" ".join(parser.text))
        bandcamp_profiles = []
        for link in parser.links:
            target = clean_url(urljoin(profile_url, link.get("href", "")))
            host = urlsplit(target).netloc.lower()
            if host.endswith(".bandcamp.com") and host != "bandcamp.com":
                if target not in bandcamp_profiles:
                    bandcamp_profiles.append(target)
        results = []
        checked = []
        for bandcamp_url in bandcamp_profiles[:2]:
            checked.append(bandcamp_url)
            for item in bandcamp_candidates(
                bandcamp_url,
                f"Bandcamp Artist-Profil – {artist['name']}",
                expected_artist=artist["name"],
                artist_page_url=artist["url"],
                profile_genres=profile_genres,
            ):
                results.append(item)
        return results, checked, "ok"
    except Exception as exc:
        print("ARTIST_BANDCAMP_ERROR", artist.get("name", ""), type(exc).__name__, str(exc)[:120])
        return [], [], type(exc).__name__


def discover_nachtfragment_artist_releases(found: dict, existing: set[str]) -> list[dict]:
    """Search every listed Nachtfragment artist; only strict release candidates pass."""
    artists = load_nachtfragment_artists()
    status = []
    print("NACHTFRAGMENT_ARTISTS", len(artists))
    for index, artist in enumerate(artists, 1):
        name = artist["name"]
        print(f"ARTIST_SEARCH {index}/{len(artists)} {name}")
        try:
            links, provider_status = artist_search_sources(name)
            accepted = 0
            checked = 0
            for result in links:
                checked += 1
                candidate = parse_article(
                    result["url"],
                    f"{result.get('provider', 'Websuche')} – Nachtfragment Artist: {name}",
                    "artist_search",
                    expected_artist=name,
                    artist_page_url=artist["url"],
                )
                if candidate:
                    pair = (candidate["artist_guess"].strip().casefold() + "|" +
                            candidate["release_title_guess"].strip().casefold())
                    candidate["already_in_chart"] = pair in existing
                    candidate["discovery_provider"] = result.get("provider", "")
                    found.setdefault(candidate["id"], candidate)
                    accepted += 1
                time.sleep(0.12)
            bandcamp_items, bandcamp_profiles, bandcamp_status = discover_artist_bandcamp(artist)
            for item in bandcamp_items:
                pair = (item["artist_guess"].strip().casefold() + "|" +
                        item["release_title_guess"].strip().casefold())
                item["already_in_chart"] = pair in existing
                found.setdefault(item["id"], item)
                accepted += 1
            status.append({
                "name": f"Nachtfragment Artist – {name}",
                "artist": name,
                "artist_url": artist["url"],
                "providers": provider_status,
                "bandcamp_profiles": bandcamp_profiles,
                "bandcamp_status": bandcamp_status,
                "results_checked": checked,
                "candidates": accepted,
            })
        except Exception as exc:
            print("ARTIST_SEARCH_ERROR", name, type(exc).__name__, str(exc)[:160])
            status.append({
                "name": f"Nachtfragment Artist – {name}",
                "artist": name,
                "artist_url": artist["url"],
                "error": type(exc).__name__,
                "candidates": 0,
            })
        time.sleep(0.25)
    print("ARTIST_SOURCES_CHECKED", len(status))
    print("ARTIST_BANDCAMP_PROFILES", sum(len(x.get("bandcamp_profiles", [])) for x in status))
    print("ARTIST_CANDIDATES", sum(x.get("candidates", 0) for x in status))
    return status



AUTO_APPROVAL_SOURCE_HOSTS = {
    "side-line.com", "post-punk.com", "regenmag.com", "idieyoudie.com",
    "brutalresonance.com", "obscuresound.com", "coldtransmission.com",
    "chaindlk.com", "soundsandshadows.com",
    "medienkonverter.de", "thesanctuarygate.com", "thequietus.com",
    "recordoftheday.com", "thelineofbestfit.com",
}
AUTO_REJECT_WORDS = re.compile(
    r"\b(remix(?:es|ed|ing)?|rework|reworked|reissue|re-issue|re-release|"
    r"rerelease|remaster(?:ed)?|anniversary edition|compilation|tribute album)\b",
    re.I,
)

def auto_publish_candidates(candidates: list[dict]) -> tuple[list[dict], list[dict]]:
    """Automatically approve only dated, genre-matched releases from trusted sources."""
    try:
        chart = json.loads(CHART_FILE.read_text(encoding="utf-8"))
    except Exception as exc:
        raise RuntimeError(f"Existing chart cannot be read safely: {exc}") from exc
    tracks = chart.get("tracks")
    if not isinstance(tracks, list) or len(tracks) != 50:
        raise RuntimeError("Automatic publication stopped: existing Top 50 must contain exactly 50 tracks.")

    known = {
        str(row.get("artist", "")).strip().casefold() + "|" +
        str(row.get("title", "")).strip().casefold()
        for row in tracks if isinstance(row, dict)
    }
    eligible = []
    seen = set(known)
    for item in candidates:
        artist = re.sub(r"\s+", " ", str(item.get("artist_guess", "")).strip())
        title = re.sub(r"\s+", " ", str(item.get("release_title_guess", "")).strip())
        release_text = " ".join([
            str(item.get("headline", "")), artist, title,
            str(item.get("format_guess", "")),
        ])
        release_date = str(item.get("release_date", "")).strip()
        tags = item.get("genre_tags") or []
        source_url = clean_url(item.get("source_url", ""))
        host = urlsplit(source_url).netloc.lower()
        trusted_source = any(host == domain or host.endswith("." + domain)
                             for domain in AUTO_APPROVAL_SOURCE_HOSTS)
        # Bandcamp is trusted for automatic approval only when the release was
        # reached through a Bandcamp profile explicitly linked from that artist's
        # Nachtfragment page, and the release page itself is the primary source.
        if (item.get("nachtfragment_artist") is True
                and item.get("artist_identity_verified_by")
                and "bandcamp.com" in host
                and clean_url(item.get("primary_release_url", "")) == source_url):
            trusted_source = True
        reason = ""
        if not artist or not title:
            reason = "Artist oder Titel nicht eindeutig erkannt."
        elif not release_date:
            reason = "Kein eindeutig belegtes Veröffentlichungsdatum."
        else:
            try:
                released = date.fromisoformat(release_date)
            except ValueError:
                released = None
                reason = "Veröffentlichungsdatum ist nicht gültig."
            if released and (released > TODAY or released < TODAY - timedelta(days=DAYS_BACK)):
                reason = "Veröffentlichungsdatum liegt außerhalb des aktuellen Recherchefensters."
        if not reason and not tags:
            reason = "Kein passendes Dark-Music-Genre erkannt."
        if not reason and not trusted_source:
            reason = "Quelle gehört nicht zu den freigegebenen Szene-/Musikquellen."
        if not reason and AUTO_REJECT_WORDS.search(release_text):
            reason = "Remix, Reissue, Remaster, Compilation oder Tribute – automatisch ausgeschlossen."
        pair = artist.casefold() + "|" + title.casefold()
        if not reason and pair in seen:
            reason = "Titel ist bereits in den Charts oder in dieser Recherche vorhanden."
        if reason:
            item["status"] = "not_auto_approved"
            item["automatic_review_reason"] = reason
            continue

        fmt = str(item.get("format_guess", "Release"))
        if re.search(r"\balbum\b", release_text, re.I):
            fmt = "Album"
        elif re.search(r"\bep\b", release_text, re.I):
            fmt = "EP"
        elif re.search(r"\bsingle|track|song\b", release_text, re.I):
            fmt = "Single"
        primary = clean_url(item.get("primary_release_url", ""))
        entry = {
            "position": 0,
            "artist": artist,
            "title": title,
            "genre": " / ".join(tags),
            "release": release_date,
            "format": fmt,
            "source": source_url,
            "primary_source": primary or source_url,
            "secondary_source": source_url,
            "movement": "new",
            "automatic_approval": True,
        }
        bandcamp = primary if "bandcamp.com" in urlsplit(primary).netloc.lower() else clean_url(item.get("artist_bandcamp_url", ""))
        if bandcamp:
            entry["bandcamp"] = bandcamp
        eligible.append((release_date, artist.casefold(), title.casefold(), entry, item))
        seen.add(pair)

    eligible.sort(key=lambda row: (row[0], row[1], row[2]), reverse=True)
    published = [row[3] for row in eligible]
    if published:
        combined = published + tracks
        chart["tracks"] = combined[:50]
        for position, row in enumerate(chart["tracks"], 1):
            row["position"] = position
            row.pop("automatic_approval", None)
        chart["updated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        methodology = chart.setdefault("methodology", {})
        methodology["last_checked"] = TODAY.isoformat()
        methodology["last_check_summary"] = (
            f"{len(published)} automatisch geprüfte Neuveröffentlichung(en) aufgenommen. "
            "Sortierung der Neuzugänge nach belegtem Veröffentlichungsdatum; Top 50 auf 50 Titel begrenzt."
        )
        notes = methodology.setdefault("audit_notes", [])
        notes.append(
            f"{TODAY.isoformat()}: {len(published)} Neuveröffentlichung(en) nach automatischen "
            "Quellen-, Genre-, Datums-, Dubletten- und Reissue-Prüfungen aufgenommen."
        )
        tmp = CHART_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(chart, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(CHART_FILE)

    for release_date, artist_key, title_key, entry, item in eligible:
        item["status"] = "auto_approved_and_published"
        item["automatic_review_reason"] = "Alle automatischen Prüfungen bestanden; in die Top 50 übernommen."
        item["published_position"] = next(
            row["position"] for row in json.loads(CHART_FILE.read_text(encoding="utf-8"))["tracks"]
            if str(row.get("artist", "")).casefold() == entry["artist"].casefold()
            and str(row.get("title", "")).casefold() == entry["title"].casefold()
        )
    return published, candidates


def merge_candidate_evidence(found: dict) -> int:
    """Attach independent corroborating sources to matching artist/release candidates."""
    groups = {}
    for item in found.values():
        artist = normalized_artist_text(item.get("artist_guess", ""))
        title = normalized_artist_text(item.get("release_title_guess", ""))
        if artist and title:
            groups.setdefault((artist, title), []).append(item)
    merged = 0
    for items in groups.values():
        sources = []
        seen_urls = set()
        for item in items:
            url = clean_url(item.get("source_url", ""))
            if url and url not in seen_urls:
                seen_urls.add(url)
                sources.append({
                    "publisher": item.get("publisher", ""),
                    "url": url,
                    "kind": "linked_artist_bandcamp" if item.get("artist_identity_verified_by") else "independent_editorial_or_search",
                })
        if len(sources) > 1:
            for item in items:
                item["corroborating_sources"] = [source for source in sources if source["url"] != clean_url(item.get("source_url", ""))]
                item["corroboration_count"] = len(sources)
            merged += 1
    return merged


def main():
    found = {}
    source_status = []
    for source in SOURCES:
        print("SOURCE", source["name"], source["url"])
        if source["kind"] == "bandcamp":
            items = bandcamp_candidates(source["url"], source["name"])
            for item in items:
                found.setdefault(item["id"], item)
            source_status.append({"name": source["name"], "url": source["url"], "candidates": len(items)})
            time.sleep(0.5)
            continue
        try:
            final_url, body = fetch(source["url"])
            if not body:
                raise RuntimeError("no HTML response")
            parser = PageParser()
            parser.feed(body)
            links = []
            for link in parser.links:
                headline = link["text"]
                target = clean_url(urljoin(final_url, link["href"]))
                if not target or target == clean_url(final_url) or len(headline) < 18:
                    continue
                if urlsplit(target).netloc != urlsplit(final_url).netloc:
                    continue
                if not RELEASE_WORDS.search(headline) and not re.search(r"new releases|single|album|ep|premiere", headline, re.I):
                    continue
                if REISSUE_WORDS.search(headline):
                    continue
                links.append((headline, target))
            # Fetch newest-looking article links only; de-duplicate before detail requests.
            unique = []
            seen_urls = set()
            for headline, target in links:
                if target not in seen_urls:
                    unique.append((headline, target))
                    seen_urls.add(target)
            count = 0
            for headline, target in unique[:MAX_ARTICLES_PER_SOURCE]:
                candidate = parse_article(target, source["name"], source["kind"])
                if candidate:
                    found.setdefault(candidate["id"], candidate)
                    count += 1
                time.sleep(0.15)
            source_status.append({"name": source["name"], "url": source["url"], "article_links": len(unique), "candidates": count})
        except Exception as exc:
            print("SOURCE_ERROR", source["name"], type(exc).__name__, str(exc)[:180])
            source_status.append({"name": source["name"], "url": source["url"], "error": type(exc).__name__})
        time.sleep(0.6)

    existing = load_existing_chart_ids()
    artist_status = discover_nachtfragment_artist_releases(found, existing)
    corroborated_releases = merge_candidate_evidence(found)
    print("CROSS_SOURCE_CORROBORATED_RELEASES", corroborated_releases)
    candidates = list(found.values())
    for item in candidates:
        pair = (item.get("artist_guess", "").strip().casefold() + "|" +
                item.get("release_title_guess", "").strip().casefold())
        item["already_in_chart"] = bool(pair != "|" and pair in existing)
    candidates.sort(key=lambda x: (x.get("release_date") or x.get("article_date") or "", x.get("publisher", "")), reverse=True)
    published, candidates = auto_publish_candidates(candidates)
    payload = {
        "title": "Nachtfragment Music Charts – Recherchekandidaten",
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "approval_required": False,
        "automatic_approval": True,
        "automatic_publication": True,
        "auto_approved_count": len(published),
        "source_count": len(SOURCES) + len(artist_status),
        "sources_checked": source_status + artist_status,
        "nachtfragment_artist_count": len(artist_status),
        "nachtfragment_artist_candidates": sum(x.get("candidates", 0) for x in artist_status),
        "candidate_count": len(candidates),
        "candidates": candidates,
        "note": "Recherche aus redaktionellen Websites (einschließlich Cold Transmission, Chain D.L.K. und Sounds and Shadows), zusätzlichen offiziellen Label-Bandcamp-Katalogen (Icy Cold Records, Young & Cold Records und Metropolis Records), Bandcamp-Genre-Seiten, den auf Nachtfragment-Artistseiten verlinkten Bandcamp-Profilen sowie unabhängigen öffentlichen Suchen (Google News und Bing). Automatische Freigabe und Veröffentlichung nur bei eindeutig erkanntem Artist und Titel, explizitem Veröffentlichungsdatum im 45-Tage-Fenster, passendem Genre und freigegebener Quelle. Reissues, Remixe, Remaster, Compilations, Dubletten und undatierte Kandidaten werden ausgeschlossen."
    }
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUTPUT_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(OUTPUT_FILE)
    print("SOURCES_CHECKED", len(source_status))
    print("CANDIDATES", len(candidates))
    print("OUTPUT", OUTPUT_FILE)

if __name__ == "__main__":
    main()
