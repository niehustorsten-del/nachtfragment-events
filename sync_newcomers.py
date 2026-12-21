#!/usr/bin/env python3
"""Synchronize the Nachtfragment Newcomer directory with published artist portraits.

Only adds a portrait automatically when its page contains an explicit,
unambiguous formation/project-start statement and a year from 2016 through 2026.
Existing editorial entries are preserved. No guessed dates are accepted.
"""
from __future__ import annotations

import concurrent.futures
import html
import json
import re
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
ARTISTS_FILE = DATA / "artists.json"
NEWCOMERS_FILE = DATA / "newcomers.json"
START_YEAR, END_YEAR = 2016, 2026
UA = "Mozilla/5.0 (compatible; NachtfragmentNewcomerBot/1.0; +https://nachtfragment.de)"
TIMEOUT = 12

class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip = 0
    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg"):
            self.skip += 1
    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg") and self.skip:
            self.skip -= 1
    def handle_data(self, data):
        if not self.skip and data.strip():
            self.parts.append(data.strip())

def norm(value):
    return " ".join(re.findall(r"[^\\W_]+", str(value or "").casefold(), re.UNICODE))

def load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default

def fetch_text(url):
    request = Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml"})
    with urlopen(request, timeout=TIMEOUT) as response:
        raw = response.read(2_000_000).decode("utf-8", "replace")
    parser = TextExtractor()
    parser.feed(raw)
    return " ".join(parser.parts)

def extract_formation_year(text):
    text = html.unescape(text or "")
    years = range(START_YEAR, END_YEAR + 1)
    year_group = "(?:" + "|".join(map(str, years)) + ")"
    patterns = [
        r"\\b(?:formed|founded|established|created)\\s+(?:in\\s+)?" + year_group + r"\\b",
        r"\\b(?:started|began)\\s+(?:the\\s+)?(?:project|band|duo|group)?\\s*(?:in\\s+)?" + year_group + r"\\b",
        r"\\b" + year_group + r"\\s+(?:saw the formation of|marked the formation of)\\b",
        r"\\b(?:gegründet|gründete|entstand|entstanden|gründung|startete)\\D{0,45}" + year_group + r"\\b",
        r"\\b" + year_group + r"\\D{0,45}\\b(?:gegründet|gegründete|gegründeten|entstand|entstanden)\\b",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            years_found = re.findall(year_group, match.group(0))
            if years_found:
                return int(years_found[0]), match.group(0)[:220]
    return None, ""

def guess_genres(text):
    terms = [
        "Darkwave", "Coldwave", "Post-Punk", "Gothic Rock", "Deathrock",
        "EBM", "Dark Electro", "Industrial", "Synthpop", "Minimal Synth",
        "New Wave", "Electropunk", "Neofolk", "Experimental Electronic"
    ]
    low = (text or "").casefold()
    found = []
    for term in terms:
        variants = [term.casefold(), term.casefold().replace("-", " ")]
        if any(v in low for v in variants):
            found.append(term)
    return found[:6]

def main():
    directory = load_json(NEWCOMERS_FILE, {"version": 1, "items": []})
    artist_data = load_json(ARTISTS_FILE, {"artists": []})
    items = directory.get("items", [])
    if not isinstance(items, list):
        raise SystemExit("ERROR: newcomers.json items is not a list")
    if not isinstance(artist_data.get("artists"), list):
        raise SystemExit("ERROR: artists.json artists is not a list")

    by_name = {norm(x.get("name")): x for x in items if isinstance(x, dict) and x.get("name")}
    # Internal links are always synchronized from the authoritative live artist index.
    artists = []
    for artist in artist_data["artists"]:
        if not isinstance(artist, dict):
            continue
        name = str(artist.get("name") or "").strip()
        url = str(artist.get("nachtfragment_url") or "").strip()
        if name and url.startswith("https://nachtfragment.de/index.php/artists/"):
            artists.append((name, url, norm(name)))

    # Add or update internal links for every existing newcomer with a matching portrait.
    for item in items:
        key = norm(item.get("name"))
        match = next((a for a in artists if a[2] == key), None)
        if match:
            item["nachtfragment_url"] = match[1]

    # Inspect portrait pages for explicit project-start statements.
    def inspect(row):
        name, url, key = row
        try:
            text = fetch_text(url)
            year, evidence = extract_formation_year(text)
            if year is None:
                return None
            return {
                "name": name, "year": year, "country": "",
                "genres": guess_genres(text),
                "description": "",
                "nachtfragment_url": url,
                "source_url": url,
                "evidence": evidence,
                "approval": "auto-approved-explicit-portrait-evidence"
            }
        except Exception as exc:
            print(f"PORTRAIT_FETCH_ERROR name={name!r} error={type(exc).__name__}:{str(exc)[:120]}")
            return None

    added = 0
    checked = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        futures = [pool.submit(inspect, row) for row in artists]
        for future in concurrent.futures.as_completed(futures):
            checked += 1
            candidate = future.result()
            if not candidate:
                continue
            key = norm(candidate["name"])
            existing = by_name.get(key)
            if existing:
                # Do not silently overwrite an editorial year; add evidence for review/audit.
                existing.setdefault("evidence_checked", candidate["evidence"])
                existing.setdefault("nachtfragment_url", candidate["nachtfragment_url"])
                continue
            candidate["status"] = "approved"
            candidate["description"] = (
                "Auf Nachtfragment veröffentlichtes Künstlerporträt. "
                "Der Projektbeginn ist im Porträt ausdrücklich mit einem Jahr belegt."
            )
            items.append(candidate)
            by_name[key] = candidate
            added += 1

    # Normalize and sort. Preserve all editorial fields and links.
    for item in items:
        item["year"] = int(item["year"])
        item.setdefault("genres", [])
        item.setdefault("country", "")
        item.setdefault("description", "")
        item.setdefault("external_urls", [])
        item.setdefault("status", "approved")
    items.sort(key=lambda x: (x["year"], norm(x["name"])))
    directory["version"] = 1
    directory["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    directory["source"] = "Editorial seed plus automatic synchronization of Nachtfragment artist portraits with explicit formation-year evidence."
    directory["count"] = len(items)
    directory["range"] = {"from": START_YEAR, "to": END_YEAR}
    directory["approval_mode"] = "automatic only with explicit year evidence"
    directory["items"] = items
    NEWCOMERS_FILE.write_text(json.dumps(directory, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    print(f"ARTIST_PORTRAITS_CHECKED={checked}")
    print(f"NEW_PORTRAITS_AUTO_APPROVED={added}")
    print(f"NEWCOMER_DIRECTORY_TOTAL={len(items)}")

if __name__ == "__main__":
    main()
