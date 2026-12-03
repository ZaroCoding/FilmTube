"""Step 1 (Collect): export every video in the owner's YouTube playlist.

Needs YOUTUBE_API_KEY in .env (see .env.example). The playlist is PLAYLIST below;
set YOUTUBE_PLAYLIST_ID in .env (a PL... id or a full playlist URL) to override it.

Output: data/raw/playlist.jsonl, one video per line.

Usage:
    python scripts/02_fetch_playlist.py
"""

import json
import os
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import requests
from dotenv import load_dotenv

PLAYLIST = "https://www.youtube.com/playlist?list=PLRfQ_zU4-KNs"

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "raw" / "playlist.jsonl"
API = "https://www.googleapis.com/youtube/v3/playlistItems"


def playlist_id(value):
    value = value.strip()
    if "list=" in value:
        return parse_qs(urlparse(value).query)["list"][0]
    return value


def main():
    load_dotenv(ROOT / ".env")
    key = os.getenv("YOUTUBE_API_KEY", "").strip()
    if not key:
        sys.exit("No YOUTUBE_API_KEY found. Copy .env.example to .env and fill in your key.")
    pid = playlist_id(os.getenv("YOUTUBE_PLAYLIST_ID") or PLAYLIST)
    print(f"Playlist id: {pid} ({len(pid)} characters)")

    rows, token = [], None
    while True:
        params = {"part": "snippet,contentDetails", "playlistId": pid,
                  "maxResults": 50, "key": key}
        if token:
            params["pageToken"] = token
        r = requests.get(API, params=params, timeout=60)
        if r.status_code != 200:
            err = r.json().get("error", {})
            reason = (err.get("errors") or [{}])[0].get("reason", "")
            hints = {
                "playlistNotFound": "YouTube can't find this playlist. It may be private "
                                    "(make it Public or Unlisted), or the link was cut off "
                                    "- copy the full link from the browser address bar.",
                "keyInvalid": "The API key in .env isn't valid.",
                "badRequest": "The API key in .env isn't valid.",
                "accessNotConfigured": "Enable 'YouTube Data API v3' for this key's "
                                       "Google Cloud project.",
                "quotaExceeded": "Today's API quota is used up; try again tomorrow.",
            }
            sys.exit(f"YouTube API error ({r.status_code} {reason}): "
                     f"{hints.get(reason, err.get('message', r.text[:300]))}")
        data = r.json()
        for it in data.get("items", []):
            sn, cd = it["snippet"], it.get("contentDetails", {})
            title = sn.get("title", "")
            rows.append({
                "video_id": cd.get("videoId") or sn.get("resourceId", {}).get("videoId"),
                "title": title,
                "channel": sn.get("videoOwnerChannelTitle"),
                "position": sn.get("position"),
                "added_to_playlist_at": sn.get("publishedAt"),
                "video_published_at": cd.get("videoPublishedAt"),
                "unavailable": title in ("Deleted video", "Private video"),
            })
        token = data.get("nextPageToken")
        if not token:
            break

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    bad = sum(r["unavailable"] for r in rows)
    print(f"Saved {len(rows)} videos to {OUT.relative_to(ROOT)} "
          f"({bad} deleted/private, {len(rows) - bad} available)\n")
    for row in rows[:5]:
        print(f"  #{row['position']:<4} {row['video_id']}  {row['title'][:60]}  - {row['channel']}")


if __name__ == "__main__":
    main()
