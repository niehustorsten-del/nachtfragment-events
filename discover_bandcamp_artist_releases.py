#!/usr/bin/env python3
"""Add one current public Bandcamp release to each selected Nachtfragment artist page."""
from __future__ import annotations
import hashlib, json, re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from discover_artist_videos import bandcamp_embed, fetch_page, host

ROOT = Path(__file__).resolve().parent
PROFILES = ROOT / "data" / "bandcamp-artist-profiles.json"
OUTPUT = ROOT / "data" / "artist-video-candidates.json"

def load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default

def release_links(profile_url, parser):
    found, seen = [], set()
    for raw in parser.links:
        url = urljoin(profile_url, raw)
        parts = urlsplit(url)
        if not host(url).endswith("bandcamp.com"):
            continue
        if not re.search(r"/(?:album|track)/[^/]+/?$", parts.path, re.I):
            continue
        clean = parts._replace(query="", fragment="").geturl()
        if clean not in seen:
            seen.add(clean)
            found.append(clean)
    albums = [u for u in found if "/album/" in urlsplit(u).path.lower()]
    tracks = [u for u in found if "/track/" in urlsplit(u).path.lower()]
    return albums + tracks

def main():
    profiles = load(PROFILES, [])
    data = load(OUTPUT, {"items": []})
    items = [x for x in data.get("items", []) if isinstance(x, dict)]
    by_key = {(x.get("artist_slug"), x.get("url")) for x in items}
    added = 0
    for artist in profiles:
        slug, name, profile = artist["slug"], artist["name"], artist["url"]
        try:
            music_url = urljoin(profile, "music")
            final, listing = fetch_page(music_url)
            links = release_links(final, listing)
            embed = None
            release_title = ""
            for release in links[:12]:
                embed = bandcamp_embed(release)
                if not embed:
                    continue
                try:
                    _, release_page = fetch_page(release)
                    release_title = " ".join(release_page.title_text).strip()
                    release_title = re.sub(r"\s*[|–-]\s*Bandcamp.*$", "", release_title, flags=re.I).strip()
                except Exception:
                    release_title = ""
                break
            if not embed:
                print(f"BANDCAMP_NO_PUBLIC_RELEASE {slug}", flush=True)
                continue
            if (slug, embed) in by_key:
                print(f"BANDCAMP_ALREADY_PRESENT {slug}", flush=True)
                continue
            title = release_title or f"{name} · Bandcamp-Veröffentlichung"
            item = {
                "id": hashlib.sha256((slug + "|" + embed).encode()).hexdigest()[:20],
                "artist_slug": slug,
                "artist_name": name,
                "title": title[:300],
                "summary": "Öffentliche Bandcamp-Veröffentlichung auf dem offiziellen Künstlerprofil.",
                "platform": "bandcamp",
                "url": embed,
                "published_at": "",
                "source": "Nachtfragment artist page · verified Bandcamp profile",
                "discovery_method": "official-link-crawl",
                "artist_match": True,
                "status": "auto_discovered",
                "verified_official": False,
                "discovered_at": datetime.now(timezone.utc).isoformat(timespec="seconds")
            }
            items.append(item)
            by_key.add((slug, embed))
            added += 1
            print(f"BANDCAMP_ADDED {slug}: {title[:100]}", flush=True)
        except Exception as exc:
            print(f"BANDCAMP_PROFILE_ERROR {slug}: {type(exc).__name__}: {str(exc)[:120]}", flush=True)
    data.update({
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "added_bandcamp_profiles": added,
        "bandcamp_profile_count": len(profiles),
        "items": sorted(items, key=lambda x: x.get("discovered_at", ""), reverse=True)[:10000]
    })
    tmp = OUTPUT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(OUTPUT)
    print(f"BANDCAMP_PROFILE_SYNC_DONE profiles={len(profiles)} added={added}", flush=True)

if __name__ == "__main__":
    main()
