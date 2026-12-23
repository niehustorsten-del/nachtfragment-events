#!/usr/bin/env python3
"""Refresh the latest public upload for explicitly mapped official YouTube channels."""
from __future__ import annotations
import json, subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CHANNELS = ROOT / "data" / "artist-youtube.json"
OUTPUT = ROOT / "data" / "artist-youtube-latest.json"

def load(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}

def main():
    mapping = load(CHANNELS).get("artists", {})
    previous = load(OUTPUT).get("artists", {})
    latest = dict(previous)
    for slug, cfg in mapping.items():
        if not isinstance(cfg, dict):
            continue
        channel_url = str(cfg.get("channel_url") or "").strip().rstrip("/")
        if not channel_url.startswith("https://www.youtube.com/"):
            print(f"Skip {slug}: no valid YouTube channel URL")
            continue
        target = channel_url if channel_url.endswith("/videos") else channel_url + "/videos"
        try:
            proc = subprocess.run(
                ["yt-dlp", "--flat-playlist", "--playlist-end", "1",
                 "--dump-single-json", "--no-warnings", "--ignore-errors", target],
                check=True, capture_output=True, text=True, timeout=90
            )
            payload = json.loads(proc.stdout)
            entries = payload.get("entries") or []
            entry = next((x for x in entries if isinstance(x, dict) and x.get("id")), None)
            if not entry:
                print(f"No public video found: {slug}")
                continue
            video_id = str(entry["id"])
            if len(video_id) != 11 or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for c in video_id):
                print(f"Invalid video ID: {slug}")
                continue
            upload = str(entry.get("upload_date") or "")
            published = f"{upload[:4]}-{upload[4:6]}-{upload[6:8]}" if len(upload) == 8 else ""
            latest[slug] = {
                "video_id": video_id,
                "title": str(entry.get("title") or "")[:300],
                "published_at": published,
                "url": f"https://www.youtube.com/watch?v={video_id}",
                "channel_url": channel_url,
                "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds")
            }
            print(f"Updated {slug}: {latest[slug]['title']}")
        except Exception as exc:
            print(f"Could not refresh {slug}: {exc}")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps({
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "artists": latest
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

if __name__ == "__main__":
    main()
