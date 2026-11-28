#!/usr/bin/env python3
"""Discover public YouTube playlists and tracks for Nachtfragment Dark Music TV."""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

CHANNEL_ID = "UCgj8BhboawF7XYodLL_7peg"
API_BASE = "https://www.googleapis.com/youtube/v3"
API_KEY = os.environ.get("YOUTUBE_API_KEY", "").strip()
OUTPUT = Path("data/youtube-channel-playlists.json")
USER_AGENT = "Nachtfragment-DMTV-ChannelSync/1.0 (+https://nachtfragment.de)"
MAX_PLAYLISTS = 100
MAX_TRACKS_PER_PLAYLIST = 100


def api_get(resource: str, **params):
    if not API_KEY:
        raise RuntimeError("GitHub Secret YOUTUBE_API_KEY fehlt.")
    params.update({"key": API_KEY, "maxResults": 50})
    url = f"{API_BASE}/{resource}?{urlencode(params)}"
    request = Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"YouTube API {resource}: HTTP {exc.code}: {body[:500]}") from exc
    except (URLError, TimeoutError) as exc:
        raise RuntimeError(f"YouTube API nicht erreichbar: {exc}") from exc
    if "error" in payload:
        raise RuntimeError(f"YouTube API Fehler: {payload['error']}")
    return payload


def paged(resource: str, list_key: str, **params):
    items = []
    token = None
    while True:
        query = dict(params)
        if token:
            query["pageToken"] = token
        payload = api_get(resource, **query)
        items.extend(payload.get(list_key, []))
        token = payload.get("nextPageToken")
        if not token:
            break
    return items


def main():
    channel = api_get("channels", part="snippet,contentDetails", id=CHANNEL_ID)
    channel_items = channel.get("items", [])
    if not channel_items:
        raise RuntimeError(f"Channel-ID {CHANNEL_ID} wurde von YouTube nicht gefunden.")
    channel_info = channel_items[0]
    channel_title = channel_info.get("snippet", {}).get("title", "Nachtfragment")
    playlists_raw = paged(
        "playlists", "items", part="snippet,contentDetails",
        channelId=CHANNEL_ID
    )[:MAX_PLAYLISTS]

    playlists = []
    for row in playlists_raw:
        snippet = row.get("snippet", {})
        playlist_id = row.get("id", "")
        if not playlist_id:
            continue
        tracks_raw = paged(
            "playlistItems", "items", part="snippet,contentDetails",
            playlistId=playlist_id
        )[:MAX_TRACKS_PER_PLAYLIST]
        tracks = []
        for item in tracks_raw:
            item_snippet = item.get("snippet", {})
            details = item.get("contentDetails", {})
            video_id = details.get("videoId") or item_snippet.get("resourceId", {}).get("videoId")
            title = (item_snippet.get("title") or "").strip()
            if not video_id or title in ("Private video", "Deleted video"):
                continue
            tracks.append({
                "video_id": video_id,
                "title": title,
                "channel_title": item_snippet.get("videoOwnerChannelTitle") or item_snippet.get("channelTitle", ""),
                "position": item_snippet.get("position"),
                "published_at": details.get("videoPublishedAt") or item_snippet.get("publishedAt", ""),
                "url": f"https://www.youtube.com/watch?v={video_id}&list={playlist_id}",
            })
        playlists.append({
            "id": playlist_id,
            "title": snippet.get("title", "YouTube Playlist"),
            "description": (snippet.get("description") or "")[:500],
            "published_at": snippet.get("publishedAt", ""),
            "item_count_reported": row.get("contentDetails", {}).get("itemCount", len(tracks)),
            "track_count_loaded": len(tracks),
            "url": f"https://www.youtube.com/playlist?list={playlist_id}",
            "tracks": tracks,
        })
        # Stay comfortably below transient rate limits.
        time.sleep(0.12)

    playlists.sort(key=lambda item: item["title"].casefold())
    payload = {
        "title": "Nachtfragment – YouTube-Kanal",
        "channel_id": CHANNEL_ID,
        "channel_title": channel_title,
        "channel_url": f"https://www.youtube.com/channel/{CHANNEL_ID}",
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "playlist_count": len(playlists),
        "playlists": playlists,
        "source": "YouTube Data API v3",
        "limits": {
            "max_playlists": MAX_PLAYLISTS,
            "max_tracks_per_playlist": MAX_TRACKS_PER_PLAYLIST,
            "note": "Öffentliche Playlists des Kanals; maximal 100 Tracks je Playlist."
        }
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    temp = OUTPUT.with_suffix(".json.tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    json.loads(temp.read_text(encoding="utf-8"))
    temp.replace(OUTPUT)
    total_tracks = sum(p["track_count_loaded"] for p in playlists)
    print(f"YOUTUBE_CHANNEL_SYNC_OK channel={channel_title!r} playlists={len(playlists)} tracks={total_tracks}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"YOUTUBE_CHANNEL_SYNC_ERROR: {exc}", file=sys.stderr)
        raise
