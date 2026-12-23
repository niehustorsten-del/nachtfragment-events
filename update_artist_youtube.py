#!/usr/bin/env python3
"""Refresh the latest public upload for explicitly verified official YouTube channels."""
from __future__ import annotations
import json, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CHANNELS = ROOT / "data" / "artist-youtube.json"
OUTPUT = ROOT / "data" / "artist-youtube-latest.json"
VIDEO_ID_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")

def load(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}

def fetch_latest(target):
    # YouTube increasingly blocks some extractor clients on hosted runners.
    # Try several public clients and retain the actual stderr for diagnostics.
    attempts = [
        ["--extractor-args", "youtube:player_client=web"],
        ["--extractor-args", "youtube:player_client=web_safari"],
        ["--extractor-args", "youtube:player_client=android"],
    ]
    errors = []
    for extra in attempts:
        cmd = ["yt-dlp", "--no-flat-playlist", "--playlist-end", "1",
               "--dump-single-json", "--no-warnings", "--ignore-errors",
               *extra, target]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=35)
        if proc.returncode == 0 and proc.stdout.strip():
            try:
                payload = json.loads(proc.stdout)
                entries = payload.get("entries") or []
                entry = next((x for x in entries if isinstance(x, dict) and x.get("id")), None)
                if entry:
                    return entry
                errors.append(f"{extra[-1]}: no public video entry")
            except json.JSONDecodeError:
                errors.append(f"{extra[-1]}: invalid JSON")
        else:
            detail = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
            errors.append(f"{extra[-1]}: {detail[-1200:]}")
    raise RuntimeError(" | ".join(errors))

def main():
    mapping = load(CHANNELS).get("artists", {})
    previous = load(OUTPUT).get("artists", {})
    latest = dict(previous)
    failures = []
    refreshed = 0
    tasks = []
    for slug, cfg in mapping.items():
        if not isinstance(cfg, dict) or cfg.get("verified") is not True:
            continue
        channel_url = str(cfg.get("channel_url") or "").strip().rstrip("/")
        if not channel_url.startswith("https://www.youtube.com/"):
            failures.append(f"{slug}: invalid channel URL")
            continue
        target = channel_url if channel_url.endswith("/videos") else channel_url + "/videos"
        tasks.append((slug, channel_url, target))

    def refresh(task):
        slug, channel_url, target = task
        entry = fetch_latest(target)
        video_id = str(entry.get("id") or "")
        if len(video_id) != 11 or any(c not in VIDEO_ID_CHARS for c in video_id):
            raise RuntimeError(f"invalid video ID: {video_id!r}")
        upload = str(entry.get("upload_date") or entry.get("release_date") or "")
        if not re.fullmatch(r"\d{8}", upload):
            video_url = "https://www.youtube.com/watch?v=" + video_id
            for extra in attempts:
                detail_cmd = ["yt-dlp", "--skip-download", "--no-warnings",
                              "--dump-single-json", *extra, video_url]
                detail = subprocess.run(detail_cmd, capture_output=True, text=True, timeout=35)
                if detail.returncode == 0 and detail.stdout.strip():
                    try:
                        detail_payload = json.loads(detail.stdout)
                        candidate = str(detail_payload.get("upload_date") or detail_payload.get("release_date") or "")
                        if re.fullmatch(r"\d{8}", candidate):
                            upload = candidate
                            break
                    except json.JSONDecodeError:
                        pass
        if not re.fullmatch(r"\d{8}", upload):
            raise RuntimeError("latest public video has no verified upload date after metadata lookup")
        published = upload[:4] + "-" + upload[4:6] + "-" + upload[6:8]
        item = {
            "video_id": video_id,
            "title": str(entry.get("title") or "")[:300],
            "published_at": published,
            "url": "https://www.youtube.com/watch?v=" + video_id,
            "channel_url": channel_url,
            "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds")
        }
        return slug, item

    # Refresh channels concurrently; one slow channel cannot block the full feed.
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(refresh, task): task[0] for task in tasks}
        for future in as_completed(futures):
            slug = futures[future]
            try:
                result_slug, item = future.result()
                latest[result_slug] = item
                refreshed += 1
                print(f"Updated {result_slug}: {item['title']} ({item['video_id']})")
            except Exception as exc:
                message = f"{slug}: {exc}"
                failures.append(message)
                print(f"ERROR {message}", file=sys.stderr)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps({
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "artists": latest
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"YouTube refresh: {refreshed} updated, {len(failures)} failed.")
    if failures and refreshed == 0:
        raise SystemExit("No verified YouTube channel could be refreshed; see errors above.")

if __name__ == "__main__":
    main()
