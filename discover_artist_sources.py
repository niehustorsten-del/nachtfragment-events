#!/usr/bin/env python3
"""Discover artist news from public HTML search results without RSS, API keys or login.

Search results are candidates only. They are merged into the existing review queue;
this script never edits the approved-news file or publishes anything.
"""
from __future__ import annotations

import base64
import hashlib
import html
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, quote_plus, unquote, urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
ARTISTS_FILE = ROOT / "data" / "artists.json"
CANDIDATES_FILE = ROOT / "data" / "artist-news-candidates.json"
SOURCE_CONFIG = ROOT / "artist_news_sources.json"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 NachtfragmentActivity/1.0"
LOOKBACK_DAYS = 45
TIMEOUT = 6
MAX_WORKERS = 5
MAX_RESULTS_PER_ARTIST = 10

MUSIC_WORDS = re.compile(
    r"\b(album|ep|lp|single|song|track|release|released|music video|video|"
    r"premiere|tour|festival|concert|gig|interview|review|reviewed|rezension|darkwave|gothic|post.?punk|"
    r"industrial|ebm|synth|coldwave|new wave|bandcamp|label|remix|"
    r"konzert|veröffentlich|musikvideo|tournee|auftritt)\b", re.I
)
NOISE = re.compile(
    r"\b(weather|stock market|football|soccer|basketball|politician|election|"
    r"obituary|tribute act|cover band|customs seized|tax authority)\b", re.I
)


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def norm(value):
    return " ".join(re.findall(r"[^\W_]+", html.unescape(str(value or "")).casefold(), re.UNICODE))


def contains_artist(name, text):
    name_norm = norm(name)
    text_norm = norm(text)
    if not name_norm or not text_norm:
        return False
    if name.casefold() == "vera":
        return bool(re.search(r"(?<!\w)VeRa(?!\w)", html.unescape(str(text or ""))))
    return bool(re.search(r"(?<!\w)" + re.escape(name_norm).replace(r"\ ", r"\s+") + r"(?!\w)", text_norm))


def canonical_url(raw):
    raw = html.unescape(str(raw or "")).strip()
    if not raw:
        return ""
    if raw.startswith("//"):
        raw = "https:" + raw
    elif raw.startswith("/"):
        raw = "https://duckduckgo.com" + raw
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""
    query = parse_qs(parts.query)
    if "duckduckgo.com" in parts.netloc and query.get("uddg"):
        raw = unquote(query["uddg"][0])
        parts = urlsplit(raw)
    if "bing.com" in parts.netloc and query.get("u"):
        wrapped = query["u"][0]
        if wrapped.startswith("a1"):
            try:
                decoded = base64.urlsafe_b64decode(wrapped[2:] + "=" * (-len(wrapped[2:]) % 4)).decode("utf-8", "ignore")
                if decoded.startswith(("http://", "https://")):
                    raw = decoded
                    parts = urlsplit(raw)
            except Exception:
                pass
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""
    host = parts.netloc.lower()
    if host.endswith("duckduckgo.com") or host.endswith("google.com") or host.endswith("bing.com"):
        return ""
    return parts._replace(fragment="", query="").geturl()


class SearchResults(HTMLParser):
    """Tolerant parser for Bing and Mojeek server-rendered result pages."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items = []
        self.in_result = False
        self.in_title = False
        self.in_snippet = False
        self.current = None
        self.buffer = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = set((attrs.get("class") or "").split())
        if tag in ("li", "div") and ("b_algo" in classes or "result" in classes or "web-result" in classes):
            self.in_result = True
        if self.in_result and tag == "h2":
            self.in_title = True
            self.current = {"url": "", "title": "", "summary": ""}
        if self.in_title and tag == "a" and self.current:
            self.current["url"] = canonical_url(attrs.get("href", ""))
        if self.in_result and tag in ("p", "div") and ("b_caption" in classes or "snippet" in classes or "description" in classes):
            self.in_snippet = True
            self.buffer = []

    def handle_data(self, data):
        if self.in_title and self.current:
            self.current["title"] += data
        elif self.in_snippet:
            self.buffer.append(data)

    def handle_endtag(self, tag):
        if tag == "h2" and self.in_title:
            self.in_title = False
            if self.current and self.current.get("url") and self.current.get("title", "").strip():
                self.items.append(self.current)
                self.current = None
        if tag in ("p", "div") and self.in_snippet:
            if self.items:
                self.items[-1]["summary"] = " ".join(" ".join(self.buffer).split())
            self.in_snippet = False
            self.buffer = []
        if tag in ("li", "div") and self.in_result and not self.in_title:
            self.in_result = False


def search(query):
    providers = (
        ("Bing HTML", "https://www.bing.com/search?q=" + quote_plus(query) + "&count=10&setlang=en-US"),
        ("Mojeek HTML", "https://www.mojeek.com/search?q=" + quote_plus(query)),
    )
    for provider, url in providers:
        request = Request(url, headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en-US,en;q=0.9,de;q=0.7",
        })
        try:
            with urlopen(request, timeout=TIMEOUT) as response:
                raw = response.read(2_000_000).decode("utf-8", "replace")
            parser = SearchResults()
            parser.feed(raw)
            results = [x for x in parser.items if x.get("url") and x.get("title")]
            if results:
                return results
            print(f"HTML_SEARCH_EMPTY provider={provider}", flush=True)
        except Exception as exc:
            print(f"HTML_SEARCH_ERROR provider={provider} {type(exc).__name__} {str(exc)[:120]}", flush=True)
    return []


def parse_date(text):
    text = str(text or "")
    patterns = (
        r"\b(20\d{2}-\d{2}-\d{2})\b",
        r"\b([A-Z][a-z]{2,8}\s+\d{1,2},?\s+20\d{2})\b",
        r"\b(\d{1,2}\s+[A-Z][a-z]{2,8}\s+20\d{2})\b",
    )
    from datetime import date
    for pattern in patterns:
        match = re.search(pattern, text)
        if not match:
            continue
        value = match.group(1)
        for fmt in ("%Y-%m-%d", "%B %d, %Y", "%B %d %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y"):
            try:
                return datetime.strptime(value, fmt).replace(tzinfo=timezone.utc).isoformat(timespec="seconds")
            except ValueError:
                pass
    return ""


def category(text):
    text = text.casefold()
    if re.search(r"\b(interview|conversation|im gespräch)\b", text):
        return "Interview"
    if re.search(r"\b(video|visualizer|clip|music video)\b", text):
        return "Video"
    if re.search(r"\b(tour|festival|line.?up|concert|gig|live dates|konzert)\b", text):
        return "Tour / Live"
    if re.search(r"\b(album|lp|ep|single|release|released|premiere|track|song)\b", text):
        return "Release"
    if re.search(r"\b(review|reviewed|rezension|album review)\b", text):
        return "Review"
    return "News"


def build_queries(name, source_config):
    domains = []
    for group in source_config.get("search_domain_groups", []):
        for domain in group.get("domains", []):
            if domain not in domains:
                domains.append(domain)
    site_filter = " OR ".join("site:" + domain for domain in domains[:18])
    query = f'"{name}" (music OR band OR album OR single OR video OR tour OR festival OR concert OR interview OR review OR release)'
    if site_filter:
        query += f' OR ("{name}" ({site_filter}))'
    query += f' OR (site:facebook.com/events "{name}")'
    return [query]


def discover_artist(row, source_config, cutoff, now):
    if not isinstance(row, dict):
        return None
    name = str(row.get("name") or row.get("artist") or "").strip()
    page = str(row.get("nachtfragment_url") or row.get("url") or "").strip()
    match = re.search(r"/index\.php/artists/([a-z0-9-]+)/?$", urlsplit(page).path, re.I)
    if not name or not match:
        return None
    slug = match.group(1).lower()
    found = []
    checked = 0
    for query in build_queries(name, source_config):
        for result in search(query):
            checked += 1
            title = html.unescape(result.get("title", "")).strip()
            summary = html.unescape(result.get("summary", "")).strip()
            url = canonical_url(result.get("url"))
            combined = title + " " + summary
            if not title or not url or not contains_artist(name, combined):
                continue
            if not MUSIC_WORDS.search(combined) or NOISE.search(title):
                continue
            published = parse_date(combined)
            if published:
                try:
                    published_dt = datetime.fromisoformat(published).timestamp()
                    if published_dt < cutoff or published_dt > now.timestamp() + 2 * 86400:
                        continue
                except ValueError:
                    published = ""
            host = urlsplit(url).netloc.lower().removeprefix("www.")
            digest = hashlib.sha256((slug + "|" + url).encode()).hexdigest()[:20]
            found.append({
                "id": digest, "artist": name, "artist_slug": slug,
                "title": title[:300], "summary": summary[:700],
                "date": published, "discovered_at": now.isoformat(timespec="seconds"),
                "category": category(combined), "publisher": host, "url": url,
                "source": "Bing/Mojeek public HTML search", "source_type": "public_html_search",
                "status": "needs_review",
                "date_note": "Publication date not visible in search result" if not published else "",
            })
    unique = {}
    for item in found:
        unique.setdefault(item["url"], item)
    return {"slug": slug, "name": name, "items": list(unique.values())[:MAX_RESULTS_PER_ARTIST], "checked": checked}


def main():
    artist_data = load_json(ARTISTS_FILE, {})
    artists = artist_data.get("artists", []) if isinstance(artist_data, dict) else []
    source_config = load_json(SOURCE_CONFIG, {})
    candidate_data = load_json(CANDIDATES_FILE, {"items": []})
    existing = candidate_data.get("items", []) if isinstance(candidate_data, dict) else []
    by_key = {}
    for item in existing:
        if isinstance(item, dict):
            url = canonical_url(item.get("url"))
            slug = str(item.get("artist_slug") or "")
            if url and slug:
                by_key[(slug, url)] = item

    now = datetime.now(timezone.utc)
    cutoff = now.timestamp() - LOOKBACK_DAYS * 86400
    artist_count = 0
    added = 0
    checked = 0

    valid_artists = [row for row in artists if isinstance(row, dict)]
    artist_count = 0
    added = 0
    checked = 0

    # Bounded parallelism: one combined query per artist, with provider fallback and isolated timeouts.
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = [pool.submit(discover_artist, row, source_config, cutoff, now) for row in valid_artists]
        for future in as_completed(futures):
            try:
                result = future.result()
            except Exception as exc:
                print("ARTIST_DISCOVERY_ERROR", type(exc).__name__, str(exc)[:120], flush=True)
                continue
            if not result:
                continue
            artist_count += 1
            checked += result["checked"]
            slug = result["slug"]
            for item in result["items"]:
                key = (slug, item["url"])
                if key not in by_key:
                    by_key[key] = item
                    added += 1
            print(f"[{artist_count}/{len(valid_artists)}] {result['name']}: {len(result['items'])} HTML-Treffer", flush=True)

    merged = list(by_key.values())
    merged.sort(key=lambda x: (x.get("date") or x.get("discovered_at") or ""), reverse=True)
    payload = dict(candidate_data) if isinstance(candidate_data, dict) else {}
    payload.update({
        "updated_at": now.isoformat(timespec="seconds"),
        "artist_count": artist_count,
        "candidate_count": len(merged),
        "approval_required": True,
        "html_search_added": added,
        "html_search_checked_results": checked,
        "items": merged,
    })
    temp = CANDIDATES_FILE.with_suffix(".json.tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(CANDIDATES_FILE)
    print(f"HTML_SOURCE_DISCOVERY_DONE artists={artist_count} checked={checked} added={added} total={len(merged)} workers={MAX_WORKERS}")
    print("Alle HTML-Suchtreffer bleiben needs_review; keine News wurden automatisch veröffentlicht.")


if __name__ == "__main__":
    main()
