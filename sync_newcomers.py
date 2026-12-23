#!/usr/bin/env python3
"""Synchronize the Newcomer directory with Nachtfragment artist portraits.

An existing portrait is added automatically only when its visible page text
contains an explicit, unambiguous formation/project-start statement and a
year from 2016 through 2026. Editorial entries are preserved.
"""
from __future__ import annotations

import concurrent.futures
import html
import json
import re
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
        self.paragraphs = []
        self.links = []
        self.current_paragraph = []
        self.in_paragraph = False
        self.skip = 0
        self.last_text = ""
        self.links_open = True
    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        # Artist profile links end at the first horizontal separator; anything
        # after it belongs to embeds, translated copy, or site chrome.
        if tag == "hr":
            self.links_open = False
        if tag == "a" and self.links_open:
            href = str(attributes.get("href") or "").strip()
            # Artist profile links are printed below explicit platform labels.
            # Ignore navigation, embedded-video links, footer links and generic page chrome.
            label = re.sub(r"[^a-z]+", "", self.last_text.casefold())
            allowed_labels = {
                "facebook", "instagram", "threads", "youtube", "bandcamp",
                "soundcloud", "spotify", "tiktok", "x", "twitter",
                "website", "officialwebsite", "webseite", "offiziellewebsite",
                "deutschealternativecharts", "gewc", "klangwaldcharts"
            }
            if href.startswith("https://") and label in allowed_labels:
                self.links.append(href)
            # A label may authorize exactly the next anchor, never later links
            # in an embedded player, footer, translated section, or page chrome.
            self.last_text = ""
        if tag in ("script", "style", "noscript", "svg"):
            self.skip += 1
        elif tag == "p" and not self.skip:
            self.in_paragraph = True
            self.current_paragraph = []
    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg") and self.skip:
            self.skip -= 1
        elif tag == "p" and self.in_paragraph:
            paragraph = " ".join(self.current_paragraph).strip()
            if paragraph:
                self.paragraphs.append(paragraph)
            self.in_paragraph = False
            self.current_paragraph = []
    def handle_data(self, data):
        if not self.skip and data.strip():
            value = data.strip()
            self.parts.append(value)
            if self.in_paragraph:
                self.current_paragraph.append(value)
            self.last_text = value

def norm(value):
    return " ".join(re.findall(r"[^\W_]+", str(value or "").casefold(), re.UNICODE))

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
    if parser.in_paragraph and parser.current_paragraph:
        parser.paragraphs.append(" ".join(parser.current_paragraph).strip())
    return " ".join(parser.parts), parser.paragraphs, parser.links

def extract_formation_year(text):
    text = html.unescape(text or "")
    year_group = "(?:" + "|".join(map(str, range(START_YEAR, END_YEAR + 1))) + ")"
    patterns = [
        r"\b(?:formed|founded|established|created)\s+(?:in\s+)?" + year_group + r"\b",
        r"\b(?:started|began)\s+(?:the\s+)?(?:project|band|duo|group)?\s*(?:in\s+)?" + year_group + r"\b",
        r"\b" + year_group + r"\s+(?:saw the formation of|marked the formation of)\b",
        r"\b(?:gegründet|gründete|entstand|entstanden|gründung|startete)\D{0,45}" + year_group + r"\b",
        r"\b" + year_group + r"\D{0,45}\b(?:gegründet|gegründete|gegründeten|entstand|entstanden)\b",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            found = re.search(year_group, match.group(0))
            if found:
                return int(found.group(0)), match.group(0)[:220]
    return None, ""

def extract_description(paragraphs, name):
    """Use the opening editorial paragraph(s) from the published portrait."""
    cleaned = []
    for paragraph in paragraphs:
        value = re.sub(r"\s+", " ", html.unescape(paragraph)).strip()
        if len(value) < 55:
            continue
        low = value.casefold()
        if any(term in low for term in ("willkommen in der dunkelheit", "homemenü", "sprache", "text-zu-sprache", "nachtfragment ·")):
            continue
        # Avoid accidentally using navigation, link lists, or the English duplicate.
        if len(value) > 700:
            value = value[:697].rsplit(" ", 1)[0] + "…"
        cleaned.append(value)
        if len(cleaned) == 2 or sum(len(x) for x in cleaned) >= 300:
            break
    description = " ".join(cleaned)
    if len(description) > 360:
        description = description[:357].rsplit(" ", 1)[0] + "…"
    return description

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
    facebook_data = load_json(DATA / "facebook-artists.json", {"artists": {}})
    facebook_rows = facebook_data.get("artists", {})
    facebook_by_name = {}
    if isinstance(facebook_rows, dict):
        for row in facebook_rows.values():
            if isinstance(row, dict) and row.get("name") and row.get("facebook_url") and row.get("match_status") == "found_on_artist_page":
                facebook_by_name[norm(row["name"])] = row["facebook_url"]
    items = directory.get("items", [])
    if not isinstance(items, list):
        raise SystemExit("ERROR: newcomers.json items is not a list")
    if not isinstance(artist_data.get("artists"), list):
        raise SystemExit("ERROR: artists.json artists is not a list")

    by_name = {norm(x.get("name")): x for x in items if isinstance(x, dict) and x.get("name")}
    artists = []
    for artist in artist_data["artists"]:
        if not isinstance(artist, dict):
            continue
        name = str(artist.get("name") or "").strip()
        url = str(artist.get("nachtfragment_url") or "").strip()
        if name and url.startswith("https://nachtfragment.de/index.php/artists/"):
            artists.append((name, url, norm(name)))

    # Match the entire published artist index to existing directory entries.
    for item in items:
        key = norm(item.get("name"))
        match = next((a for a in artists if a[2] == key), None)
        if match:
            item["nachtfragment_url"] = match[1]

    def inspect(row):
        name, url, key = row
        try:
            text, paragraphs, page_links = fetch_text(url)
            year, evidence = extract_formation_year(text)
            external_urls = []
            for link in page_links:
                link = link.split("#", 1)[0].rstrip("/")
                if link.startswith("https://") and "nachtfragment.de" not in link and link not in external_urls:
                    external_urls.append(link)
            facebook_url = facebook_by_name.get(key)
            if facebook_url and facebook_url not in external_urls:
                external_urls.append(facebook_url)
            return {
                "name": name, "year": year, "country": "",
                "genres": guess_genres(text), "description": extract_description(paragraphs, name),
                "nachtfragment_url": url, "source_url": url,
                "evidence": evidence,
                "approval": "auto-approved-explicit-portrait-evidence",
                "external_urls": external_urls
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
                # Replace the previous list instead of merging: old data may contain
                # unrelated navigation, footer, or embedded-video links.
                existing["external_urls"] = candidate.get("external_urls", [])
                if candidate.get("year") is None:
                    continue
                existing.setdefault("evidence_checked", candidate["evidence"])
                existing.setdefault("nachtfragment_url", candidate["nachtfragment_url"])
                current_description = str(existing.get("description") or "").strip()
                if candidate.get("description") and (
                    not current_description
                    or current_description.startswith("Auf Nachtfragment veröffentlichtes Künstlerporträt.")
                ):
                    existing["description"] = candidate["description"]
                if not existing.get("genres") and candidate.get("genres"):
                    existing["genres"] = candidate["genres"]
                continue
            if candidate.get("year") is None:
                continue
            candidate["status"] = "approved"
            items.append(candidate)
            by_name[key] = candidate
            added += 1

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
    directory["source"] = "Editorial seed plus automatic synchronization of Nachtfragment artist portraits; external links are accepted only after explicit artist-platform labels on the portrait page."
    directory["count"] = len(items)
    directory["range"] = {"from": START_YEAR, "to": END_YEAR}
    directory["approval_mode"] = "Automatic only with explicit year evidence on a published Nachtfragment artist portrait."
    directory["items"] = items
    NEWCOMERS_FILE.write_text(json.dumps(directory, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"ARTIST_PORTRAITS_CHECKED={checked}")
    print(f"NEW_PORTRAITS_AUTO_APPROVED={added}")
    print(f"NEWCOMER_DIRECTORY_TOTAL={len(items)}")
    print("NEWCOMERS_WITH_EXTERNAL_LINKS=" + str(sum(1 for x in items if x.get("external_urls"))))

if __name__ == "__main__":
    main()
