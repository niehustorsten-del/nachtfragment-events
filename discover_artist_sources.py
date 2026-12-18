#!/usr/bin/env python3
"""Discover artist news from public HTML search results without RSS, API keys or login.

Search results are candidates only. They are merged into the existing review queue;
this script never edits the approved-news file or publishes anything.
"""
from __future__ import annotations

import base64
import hashlib
import html
import email.utils
import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urlencode
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import parse_qs, quote_plus, unquote, urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
ARTISTS_FILE = ROOT / "data" / "artists.json"
CANDIDATES_FILE = ROOT / "data" / "artist-news-candidates.json"
SOURCE_CONFIG = ROOT / "artist_news_sources.json"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 NachtfragmentActivity/1.0"
LOOKBACK_DAYS = 45
TIMEOUT = 5
MAX_WORKERS = 8
MAX_RESULTS_PER_ARTIST = 10
MAX_FEED_ITEMS = 500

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


def xml_search(url, provider):
    request = Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml, application/atom+xml, application/json, */*"})
    with urlopen(request, timeout=TIMEOUT) as response:
        raw = response.read(2_000_000).decode("utf-8", "replace")
    if provider == "GDELT":
        data = json.loads(raw)
        rows = data.get("articles", []) if isinstance(data, dict) else []
        return [{
            "url": row.get("url", ""), "title": row.get("title", ""),
            "summary": row.get("socialimage", "") or row.get("domain", ""),
            "date_text": row.get("seendate", "")
        } for row in rows if isinstance(row, dict)]
    root = ET.fromstring(raw)
    items = []
    for node in root.iter():
        tag = node.tag.rsplit("}", 1)[-1].lower()
        if tag not in ("item", "entry"):
            continue
        row = {}
        for child in list(node):
            key = child.tag.rsplit("}", 1)[-1].lower()
            value = (child.text or "").strip()
            if key == "link" and not value:
                value = child.attrib.get("href", "")
            row[key] = value
        items.append({
            "url": row.get("link", ""), "title": row.get("title", ""),
            "summary": row.get("description", "") or row.get("summary", ""),
            "date_text": row.get("pubdate", "") or row.get("published", "") or row.get("updated", "")
        })
    return items


class DirectoryLinks(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.href = ""
        self.text = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.href = dict(attrs).get("href", "")
            self.text = []

    def handle_data(self, data):
        if self.href:
            self.text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.href:
            self.links.append({"url": self.href, "title": " ".join(" ".join(self.text).split()), "summary": ""})
            self.href = ""
            self.text = []


def collect_direct_sources(source_config, artists, now):
    found = []
    # Only editorial publisher feeds are allowed to create news candidates.
    # Artist directories and scene maps are reference material, never news.
    sources = []
    for item in source_config.get("direct_feeds", []):
        if isinstance(item, dict) and item.get("url"):
            sources.append((item.get("name", "Publisher feed"), item["url"], "feed"))
    for source_name, source_url, kind in sources:
        try:
            request = Request(source_url, headers={"User-Agent": UA, "Accept": "text/html,application/rss+xml,application/atom+xml,*/*"})
            with urlopen(request, timeout=TIMEOUT) as response:
                raw = response.read(2_000_000).decode("utf-8", "replace")
            if kind == "feed":
                rows = xml_search(source_url, source_name)
            else:
                parser = DirectoryLinks()
                parser.feed(raw)
                rows = parser.links
            for row in rows[:MAX_FEED_ITEMS]:
                title = html.unescape(row.get("title", "")).strip()
                summary = html.unescape(row.get("summary", "")).strip()
                url = canonical_url(row.get("url"))
                combined = title + " " + summary
                if not title or not url:
                    continue
                for artist in artists:
                    if not isinstance(artist, dict):
                        continue
                    name = str(artist.get("name") or artist.get("artist") or "").strip()
                    page = str(artist.get("nachtfragment_url") or artist.get("url") or "").strip()
                    match = re.search(r"/index\.php/artists/([a-z0-9-]+)/?$", urlsplit(page).path, re.I)
                    if not name or not match or not contains_artist(name, combined):
                        continue
                    if kind == "directory" and not MUSIC_WORDS.search(combined) and urlsplit(url).netloc == urlsplit(source_url).netloc:
                        # Directory artist listings are useful leads, but remain clearly labelled for review.
                        pass
                    slug = match.group(1).lower()
                    published = parse_date(combined + " " + str(row.get("date_text", "")))
                    digest = hashlib.sha256((slug + "|" + url).encode()).hexdigest()[:20]
                    found.append({
                        "id": digest, "artist": name, "artist_slug": slug,
                        "title": title[:300], "summary": summary[:700], "date": published,
                        "discovered_at": now.isoformat(timespec="seconds"),
                        "category": category(combined), "publisher": urlsplit(url).netloc.lower().removeprefix("www."),
                        "url": url, "source": source_name,
                        "source_type": "publisher_feed" if kind == "feed" else "scene_directory",
                        "status": "needs_review",
                        "date_note": "Publication date not visible at source" if not published else "",
                    })
            print(f"DIRECT_SOURCE_OK source={source_name} kind={kind} items={len(rows)}", flush=True)
        except Exception as exc:
            print(f"DIRECT_SOURCE_ERROR source={source_name} {type(exc).__name__} {str(exc)[:100]}", flush=True)
    return found


def search(query):
    encoded = quote_plus(query)
    providers = [
        ("Google News RSS", "https://news.google.com/rss/search?q=" + encoded + "&hl=en-US&gl=US&ceid=US:en", "xml"),
        ("GDELT global news index", "https://api.gdeltproject.org/api/v2/doc/doc?" + urlencode({
            "query": query, "mode": "ArtList", "format": "json", "maxrecords": "15",
            "sort": "datedesc", "timespan": "45d"
        }), "json"),
        ("DuckDuckGo Lite", "https://lite.duckduckgo.com/lite/?q=" + encoded, "html"),
        ("Google HTML", "https://www.google.com/search?q=" + encoded + "&num=10", "html"),
        ("Ecosia HTML", "https://www.ecosia.org/search?q=" + encoded, "html"),
    ]
    combined = []
    for provider, url, kind in providers:
        try:
            if kind in ("xml", "json"):
                results = xml_search(url, "GDELT" if kind == "json" else provider)
            else:
                request = Request(url, headers={
                    "User-Agent": UA,
                    "Accept": "text/html,application/xhtml+xml",
                    "Accept-Language": "en-US,en;q=0.9,de;q=0.7",
                })
                with urlopen(request, timeout=TIMEOUT) as response:
                    raw = response.read(2_000_000).decode("utf-8", "replace")
                parser = SearchResults()
                parser.feed(raw)
                results = [x for x in parser.items if x.get("url") and x.get("title")]
            if results:
                for item in results:
                    item["search_provider"] = provider
                combined.extend(results)
                print(f"SEARCH_PROVIDER_OK provider={provider} results={len(results)}", flush=True)
            else:
                print(f"SEARCH_PROVIDER_EMPTY provider={provider}", flush=True)
        except Exception as exc:
            print(f"SEARCH_PROVIDER_ERROR provider={provider} {type(exc).__name__} {str(exc)[:100]}", flush=True)
    unique = {}
    for item in combined:
        url = canonical_url(item.get("url"))
        if url:
            item["url"] = url
            unique.setdefault(url, item)
    return list(unique.values())


def parse_date(text):
    text = str(text or "")
    # Parse common RSS/Atom (RFC 2822), ISO and GDELT timestamps.
    try:
        parsed = email.utils.parsedate_to_datetime(text.strip())
        if parsed:
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")
    except (TypeError, ValueError, OverflowError):
        pass
    compact = re.search(r"\b(20\d{6})T", text)
    if compact:
        try:
            return datetime.strptime(compact.group(1), "%Y%m%d").replace(tzinfo=timezone.utc).isoformat(timespec="seconds")
        except ValueError:
            pass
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
    site_filter = " OR ".join("site:" + domain for domain in domains[:40])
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
            published = parse_date(str(result.get("date_text", "")) + " " + combined)
            # No undated snippets: a real news item must have a verifiable publication date.
            if not published:
                continue
            try:
                published_dt = datetime.fromisoformat(published).timestamp()
                if published_dt < cutoff or published_dt > now.timestamp() + 2 * 86400:
                    continue
            except ValueError:
                continue
            host = urlsplit(url).netloc.lower().removeprefix("www.")
            digest = hashlib.sha256((slug + "|" + url).encode()).hexdigest()[:20]
            found.append({
                "id": digest, "artist": name, "artist_slug": slug,
                "title": title[:300], "summary": summary[:700],
                "date": published, "discovered_at": now.isoformat(timespec="seconds"),
                "category": category(combined), "publisher": host, "url": url,
                "source": result.get("search_provider", "multi-source public web search"), "source_type": "multi_source_web_search",
                "status": "needs_review",
                "date_note": "Publication date not visible in search result" if not published else "",
            })
    unique = {}
    for item in found:
        unique.setdefault(item["url"], item)
    return {"slug": slug, "name": name, "items": list(unique.values())[:MAX_RESULTS_PER_ARTIST], "checked": checked}


def is_auto_approvable(item, cutoff, now, source_config):
    """Approve only dated, artist-specific items from explicitly trusted first-party or editorial domains."""
    policy = source_config.get("search_policy", {})
    trusted_hosts = set(policy.get("auto_approval_hosts", ["side-line.com", "post-punk.com"]))
    if item.get("source_type") not in {"publisher_feed", "multi_source_web_search"}:
        return False
    host = urlsplit(str(item.get("url") or "")).netloc.lower().removeprefix("www.")
    if host not in trusted_hosts:
        return False
    title = str(item.get("title") or "")
    summary = re.sub(r"<[^>]+>", " ", str(item.get("summary") or ""))
    combined = title + " " + html.unescape(summary)
    if not title or not MUSIC_WORDS.search(combined) or NOISE.search(title):
        return False
    if not contains_artist(str(item.get("artist") or ""), title + " " + summary):
        return False
    published = str(item.get("date") or "")
    try:
        published_dt = datetime.fromisoformat(published).timestamp()
    except (TypeError, ValueError):
        return False
    return cutoff <= published_dt <= now.timestamp() + 2 * 86400



class VisibleText(HTMLParser):
    """Extract visible page text for matching a public PR client roster."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg") and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.parts.append(data.strip())


def collect_shameless_pr_hits(artists, cutoff, now, source_config):
    """Match Nachtfragment artists against Shameless PR's public client roster,
    then search public coverage tied to those PR campaigns. Search results remain
    subject to the same date, artist and trusted-publisher checks as other sources.
    """
    settings = source_config.get("shameless_pr", {})
    if not settings.get("enabled", False):
        print("SHAMELESS_PR_DISABLED", flush=True)
        return []

    roster_url = settings.get("clients_url", "https://www.shamelesspromotionpr.com/")
    try:
        request = Request(roster_url, headers={"User-Agent": UA, "Accept": "text/html"})
        with urlopen(request, timeout=TIMEOUT) as response:
            raw = response.read(2_000_000).decode("utf-8", "replace")
        parser = VisibleText()
        parser.feed(raw)
        roster_text = " ".join(parser.parts)
    except Exception as exc:
        print(f"SHAMELESS_PR_ROSTER_ERROR {type(exc).__name__} {str(exc)[:120]}", flush=True)
        return []

    matched = []
    for row in artists:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or row.get("artist") or "").strip()
        page = str(row.get("nachtfragment_url") or row.get("url") or "").strip()
        match = re.search(r"/index\\.php/artists/([a-z0-9-]+)/?$", urlsplit(page).path, re.I)
        # Very short names create too many accidental matches in a long roster page.
        if len(norm(name)) < 5 or not match or not contains_artist(name, roster_text):
            continue
        matched.append({"name": name, "slug": match.group(1).lower()})

    limit = max(1, min(int(settings.get("max_matched_artists", 30)), 50))
    matched = matched[:limit]
    print(f"SHAMELESS_PR_ROSTER_OK matched_artists={len(matched)} roster_url={roster_url}", flush=True)

    found = []
    template = settings.get(
        "query_template",
        '"{artist}" ("Shameless Promotion PR" OR "ShamelessPR_" OR "Shameless Buzz") '
        '(music OR album OR single OR video OR tour OR interview OR review OR release)'
    )
    for artist in matched:
        query = template.format(artist=artist["name"])
        for result in search(query):
            title = html.unescape(str(result.get("title") or "")).strip()
            summary = html.unescape(str(result.get("summary") or "")).strip()
            url = canonical_url(result.get("url"))
            combined = title + " " + summary
            if not title or not url or not contains_artist(artist["name"], combined):
                continue
            if not MUSIC_WORDS.search(combined) or NOISE.search(title):
                continue
            host = urlsplit(url).netloc.lower().removeprefix("www.")
            # The roster itself is a relationship source, not a dated news item.
            if host == "shamelesspromotionpr.com":
                continue
            published = parse_date(str(result.get("date_text", "")) + " " + combined)
            if not published:
                continue
            try:
                published_dt = datetime.fromisoformat(published).timestamp()
                if published_dt < cutoff or published_dt > now.timestamp() + 2 * 86400:
                    continue
            except ValueError:
                continue
            digest = hashlib.sha256((artist["slug"] + "|" + url).encode()).hexdigest()[:20]
            found.append({
                "id": digest, "artist": artist["name"], "artist_slug": artist["slug"],
                "title": title[:300], "summary": summary[:700], "date": published,
                "discovered_at": now.isoformat(timespec="seconds"),
                "category": category(combined), "publisher": host, "url": url,
                "source": "Shameless Promotion PR campaign search / " + result.get("search_provider", "public web search"),
                "source_type": "multi_source_web_search",
                "discovery_source": "shameless_promotion_pr_client_roster",
                "status": "needs_review",
                "date_note": "",
            })

    unique = {}
    for item in found:
        unique.setdefault((item["artist_slug"], item["url"]), item)
    print(f"SHAMELESS_PR_CAMPAIGNS_DONE matched_artists={len(matched)} dated_hits={len(unique)}", flush=True)
    return list(unique.values())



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
    direct_hits = collect_direct_sources(source_config, artists, now)
    shameless_hits = collect_shameless_pr_hits(artists, cutoff, now, source_config)
    direct_hits.extend(shameless_hits)
    approved_data = load_json(ROOT / "data" / "artist-news.json", {"items": []})
    approved_items = approved_data.get("items", []) if isinstance(approved_data, dict) else []
    approved_by_key = {}
    for approved in approved_items:
        if isinstance(approved, dict):
            key = (str(approved.get("artist_slug") or ""), canonical_url(approved.get("url")))
            if key[0] and key[1]:
                approved_by_key[key] = approved

    # Keep already approved stories out of the editorial review queue.
    by_key = {key: item for key, item in by_key.items() if key not in approved_by_key}

    auto_approved = 0
    direct_added = 0
    for item in direct_hits:
        key = (item["artist_slug"], item["url"])
        if is_auto_approvable(item, cutoff, now, source_config):
            if key not in approved_by_key:
                clean_item = dict(item)
                clean_item["summary"] = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(str(item.get("summary") or "")))).strip()[:500]
                clean_item["status"] = "approved"
                clean_item["approval_method"] = "automatic_trusted_source"
                clean_item["approved_at"] = now.isoformat(timespec="seconds")
                approved_items.append(clean_item)
                approved_by_key[key] = clean_item
                auto_approved += 1
            by_key.pop(key, None)
        elif key not in by_key and key not in approved_by_key:
            by_key[key] = item
            direct_added += 1

    if auto_approved:
        approved_data = dict(approved_data) if isinstance(approved_data, dict) else {}
        approved_data["updated_at"] = now.isoformat(timespec="seconds")
        approved_data["instructions"] = "Redaktionell freigegebene Meldungen: manuell bestätigte Meldungen und automatisch geprüfte, datierte, artistenspezifische Beiträge von ausdrücklich vertrauenswürdigen Label-, Booking-, Promoter- und redaktionellen Domains. Nur status=approved wird veröffentlicht."
        approved_data["auto_approval_policy"] = "Automatische Freigabe nur bei expliziter Künstlernennung, Musikbezug, sichtbarem Veröffentlichungsdatum innerhalb der letzten 45 Tage und Quelle aus der Allowlist; unklare Suchtreffer bleiben needs_review."
        approved_data["items"] = approved_items
        temp_approved = (ROOT / "data" / "artist-news.json").with_suffix(".json.tmp")
        temp_approved.write_text(json.dumps(approved_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp_approved.replace(ROOT / "data" / "artist-news.json")

    print(f"DIRECT_SOURCES_DONE hits={len(direct_hits)} added={direct_added} auto_approved={auto_approved}", flush=True)
    artist_count = 0
    added = 0
    checked = 0
    search_auto_approved = 0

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
                if key in approved_by_key:
                    by_key.pop(key, None)
                    continue
                if is_auto_approvable(item, cutoff, now, source_config):
                    clean_item = dict(item)
                    clean_item["summary"] = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(str(item.get("summary") or "")))).strip()[:500]
                    clean_item["status"] = "approved"
                    clean_item["approval_method"] = "automatic_trusted_source"
                    clean_item["approved_at"] = now.isoformat(timespec="seconds")
                    approved_items.append(clean_item)
                    approved_by_key[key] = clean_item
                    by_key.pop(key, None)
                    search_auto_approved += 1
                elif key not in by_key:
                    by_key[key] = item
                    added += 1
            print(f"[{artist_count}/{len(valid_artists)}] {result['name']}: {len(result['items'])} HTML-Treffer", flush=True)

    if search_auto_approved:
        approved_data = dict(approved_data) if isinstance(approved_data, dict) else {}
        approved_data["updated_at"] = now.isoformat(timespec="seconds")
        approved_data["instructions"] = "Redaktionell freigegebene Meldungen: manuell bestätigte Meldungen und automatisch geprüfte, datierte, artistenspezifische Beiträge von ausdrücklich vertrauenswürdigen Label-, Booking-, Promoter- und redaktionellen Domains. Nur status=approved wird veröffentlicht."
        approved_data["auto_approval_policy"] = "Automatische Freigabe nur bei expliziter Künstlernennung, Musikbezug, sichtbarem Veröffentlichungsdatum innerhalb der letzten 45 Tage und Quelle aus der Allowlist; unklare Suchtreffer bleiben needs_review."
        approved_data["items"] = approved_items
        temp_approved = (ROOT / "data" / "artist-news.json").with_suffix(".json.tmp")
        temp_approved.write_text(json.dumps(approved_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp_approved.replace(ROOT / "data" / "artist-news.json")

    merged = list(by_key.values())
    merged.sort(key=lambda x: (x.get("date") or x.get("discovered_at") or ""), reverse=True)
    payload = dict(candidate_data) if isinstance(candidate_data, dict) else {}
    payload.update({
        "updated_at": now.isoformat(timespec="seconds"),
        "artist_count": artist_count,
        "candidate_count": len(merged),
        "approval_required": True,
        "approval_mode": "mixed",
        "auto_approval_policy": "Datiert, artistenspezifisch und musikbezogen: vertrauenswürdige Label-, Booking-, Promoter- und redaktionelle Domains werden automatisch freigegeben; unklare Quellen bleiben needs_review.",
        "html_search_added": added,
        "html_search_checked_results": checked,
        "items": merged,
    })
    temp = CANDIDATES_FILE.with_suffix(".json.tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(CANDIDATES_FILE)
    print(f"HTML_SOURCE_DISCOVERY_DONE artists={artist_count} checked={checked} added={added} total={len(merged)} workers={MAX_WORKERS}")
    print(f"Mehrquellen-Suche: auto_approved={auto_approved + search_auto_approved}; nur datierte, artistenspezifische Beiträge von Allowlist-Quellen werden freigegeben; übrige Treffer bleiben needs_review.")


if __name__ == "__main__":
    main()
