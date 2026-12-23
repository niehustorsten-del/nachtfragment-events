#!/usr/bin/env python3
"""Discover official YouTube channel links published on Nachtfragment artist pages."""
from __future__ import annotations
import json, re, subprocess, time, unicodedata
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.request import Request, urlopen
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parent
ARTISTS_FILE = ROOT / "data" / "artists.json"
CHANNELS_FILE = ROOT / "data" / "artist-youtube.json"
VIDEO_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")
CHANNEL_PATH = re.compile(r"^/(?:@[^/]+|channel/UC[A-Za-z0-9_-]+|c/[^/]+|user/[^/]+)(?:/videos)?/?$", re.I)

class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hrefs = []
    def handle_starttag(self, tag, attrs):
        if tag.lower() == "a":
            href = dict(attrs).get("href")
            if href:
                self.hrefs.append(href)

def load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default

def norm(value):
    value = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode().lower()
    return " ".join(re.findall(r"[a-z0-9]+", value))

def channel_matches(artist, channel):
    a, c = norm(artist), norm(channel)
    if not a or not c:
        return False
    if a in c or c in a:
        return True
    at, ct = set(a.split()), set(c.split())
    return bool(at and len(at & ct) / len(at) >= 0.6)

def page_channels(page_url):
    req = Request(page_url, headers={"User-Agent": "Mozilla/5.0 (compatible; NachtfragmentDirectoryBot/1.0)"})
    with urlopen(req, timeout=10) as response:
        html = response.read().decode("utf-8", "replace")
    parser = Links()
    parser.feed(html)
    found, seen = [], set()
    for href in parser.hrefs:
        absolute = urljoin(page_url, href)
        parts = urlsplit(absolute)
        host = (parts.hostname or "").lower()
        if host not in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
            continue
        path = parts.path.rstrip("/")
        if not CHANNEL_PATH.fullmatch(path):
            continue
        canonical = urlunsplit(("https", "www.youtube.com", path, "", ""))
        if canonical not in seen:
            seen.add(canonical)
            found.append(canonical)
    return found

def inspect_channel(url):
    target = url.rstrip("/") + "/videos"
    cmd = ["yt-dlp", "--flat-playlist", "--playlist-end", "1",
           "--dump-single-json", "--no-warnings", "--ignore-errors",
           "--extractor-args", "youtube:player_client=web", target]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=35)
    if proc.returncode != 0 or not proc.stdout.strip():
        return None, (proc.stderr or proc.stdout or "yt-dlp returned no data").strip()[-500:]
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None, "invalid extractor JSON"
    title = str(payload.get("title") or "").strip()
    if not title:
        return None, "channel title missing"
    return title, None

def main():
    artists = load(ARTISTS_FILE, {}).get("artists", [])
    data = load(CHANNELS_FILE, {"description": "Verified official YouTube channels linked directly from Nachtfragment artist pages.", "artists": {}})
    mapping = data.setdefault("artists", {})
    discovered = 0
    errors = 0
    for row in artists:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "").strip()
        page = str(row.get("nachtfragment_url") or row.get("url") or "").strip()
        match = re.search(r"/index\.php/artists/([a-z0-9-]+)/?$", urlsplit(page).path, re.I)
        if not name or not match:
            continue
        slug = match.group(1).lower()
        # Already verified channels are stable; avoid fetching the same artist page again.
        existing = mapping.get(slug)
        if isinstance(existing, dict) and existing.get("verified") is True:
            continue
        try:
            candidates = page_channels(page)
        except Exception as exc:
            print(f"Page scan failed {slug}: {exc}")
            errors += 1
            continue
        for channel_url in candidates:
            try:
                channel_title, error = inspect_channel(channel_url)
                if error:
                    print(f"Channel check failed {slug} {channel_url}: {error}")
                    continue
                if not channel_matches(name, channel_title):
                    print(f"Rejected channel mismatch {slug}: artist={name!r}, channel={channel_title!r}")
                    continue
                mapping[slug] = {
                    "channel_url": channel_url,
                    "verified_from": f"Direct YouTube channel link on {page}; channel title: {channel_title}",
                    "verified": True
                }
                discovered += 1
                print(f"Verified channel {slug}: {channel_title} ({channel_url})")
                break
            except Exception as exc:
                print(f"Channel check failed {slug} {channel_url}: {exc}")
        time.sleep(0.1)
    data["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    CHANNELS_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"YouTube channel discovery: {discovered} new verified channels; {len(mapping)} total; {errors} page errors.")

if __name__ == "__main__":
    main()
