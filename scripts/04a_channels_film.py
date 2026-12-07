"""Stage 3B, source 1a: established YouTube teaching channels about FILM.

Channels (cinematography, lighting, directing, screenwriting, film analysis,
sound, producing) are listed in data/raw/channels_film/channels.csv.

What it does, in order (every step is cached, so reruns don't refetch):
  1. List each channel's uploads with yt-dlp (flat listing: id, title, views,
     duration). Cache: data/raw/channels_film/listings/<handle>.json
  2. Shortlist videos with views >= 2x the channel's median AND >= 20,000,
     duration >= 3 minutes, minus obvious non-lessons by title (trailers,
     unboxings, reels...). Top SHORTLIST_PER_CHANNEL per channel by
     views / channel median.
  3. Fetch full metadata for each shortlisted video (no download; gives
     description, upload date, language). Cache: details/<video_id>.json
  4. Write review.csv (shortlist + descriptions) for the human/Claude judge.
     The judge's verdicts live in judgments.csv
     (video_id, keep [y/n], track_guess, teaches_reason,
     english_override [y when YouTube's language tag is wrong]).
  5. Keep judged "y" videos published >= 6 months before RUN_DATE, English,
     at most 8 per channel (best ratio first), and write
     data/processed/sources/channels_film.csv

Usage:  python scripts/04a_channels_film.py
No video or audio is ever downloaded.
"""
import json
import re
import statistics
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "channels_film"
LISTINGS = RAW / "listings"
DETAILS = RAW / "details"
OUT = ROOT / "data" / "processed" / "sources" / "channels_film.csv"

RUN_DATE = date(2026, 12, 6)
CUTOFF = "20260606"          # published on or before this (6 months before run)
MIN_VIEWS = 20_000
MIN_RATIO = 2.0
MIN_SECONDS = 180
MAX_PER_CHANNEL = 8
SHORTLIST_PER_CHANNEL = 16
PAUSE = 3                    # seconds between YouTube requests
BACKOFF = 60                 # seconds to wait after a temporary failure
PERMANENT_ERROR = re.compile(r"Private video|Video unavailable|has been removed|"
                             r"account .* terminated|members[- ]only", re.I)

EXCLUDE_TITLE = re.compile(
    r"\b(trailer|teaser|unboxing|showreel|reel|vlog|giveaway|live ?stream|"
    r"short film|music video|announcement|livestream|q ?& ?a live|premiere|"
    r"behind the scenes vlog|first look|hands[- ]on|price|deal|sale)\b",
    re.I,
)

COLUMNS = ["video_id", "url", "title", "channel", "duration_min", "views",
           "published", "source", "evidence", "evidence_links", "track_guess",
           "teaches_reason"]


def ytdlp_json(args):
    cmd = [sys.executable, "-m", "yt_dlp", "--no-warnings", "-J", *args]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0 or not r.stdout.strip():
        raise RuntimeError(r.stderr.strip()[-1500:])
    return json.loads(r.stdout)


def list_channel(handle):
    path = LISTINGS / f"{handle}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    d = ytdlp_json(["--flat-playlist", f"https://www.youtube.com/@{handle}/videos"])
    slim = {
        "handle": handle,
        "channel": d.get("channel") or d.get("uploader"),
        "channel_url": f"https://www.youtube.com/@{handle}",
        "followers": d.get("channel_follower_count"),
        "entries": [
            {"id": e.get("id"), "title": e.get("title"),
             "views": e.get("view_count"), "duration": e.get("duration")}
            for e in d.get("entries") or [] if e.get("id")
        ],
    }
    path.write_text(json.dumps(slim, ensure_ascii=False), encoding="utf-8")
    time.sleep(PAUSE)
    return slim


def video_details(vid):
    path = DETAILS / f"{vid}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    try:
        d = ytdlp_json(["--skip-download", "--no-playlist",
                        f"https://www.youtube.com/watch?v={vid}"])
        slim = {k: d.get(k) for k in ["id", "title", "upload_date", "language",
                                      "duration", "view_count", "availability",
                                      "channel", "live_status", "categories"]}
        slim["description"] = (d.get("description") or "")[:1500]
        slim["tags"] = (d.get("tags") or [])[:15]
        slim["ok"] = True
    except Exception as exc:
        msg = str(exc)
        if not PERMANENT_ERROR.search(msg):
            # network trouble or YouTube's "confirm you're not a bot" throttle:
            # don't cache, back off, and let a later rerun retry it
            print(f"  ! {vid}: temporary failure, will retry on rerun", flush=True)
            time.sleep(BACKOFF)
            return {"id": vid, "ok": False, "error": msg, "temporary": True}
        slim = {"id": vid, "ok": False, "error": msg}
    path.write_text(json.dumps(slim, ensure_ascii=False), encoding="utf-8")
    time.sleep(PAUSE)
    return slim


def main():
    LISTINGS.mkdir(parents=True, exist_ok=True)
    DETAILS.mkdir(parents=True, exist_ok=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    channels = pd.read_csv(RAW / "channels.csv")

    # 1-2. list and shortlist
    short = []
    stats = []
    for ch in channels.itertuples():
        try:
            lst = list_channel(ch.handle)
        except Exception as exc:
            print(f"  ! {ch.handle}: listing failed: {exc}")
            continue
        views = [e["views"] for e in lst["entries"] if e["views"] is not None]
        if not views:
            print(f"  ! {ch.handle}: no view counts")
            continue
        med = statistics.median(views)
        cands = []
        for e in lst["entries"]:
            v, dur = e["views"] or 0, e["duration"] or 0
            if v < MIN_VIEWS or v < MIN_RATIO * med or dur < MIN_SECONDS:
                continue
            if EXCLUDE_TITLE.search(e["title"] or ""):
                continue
            cands.append({**e, "ratio": v / med, "median": med,
                          "handle": ch.handle, "channel": lst["channel"] or ch.channel,
                          "channel_url": lst["channel_url"],
                          "default_track": ch.default_track})
        cands.sort(key=lambda c: -c["ratio"])
        stats.append((ch.handle, len(lst["entries"]), int(med), len(cands)))
        short.extend(cands[:SHORTLIST_PER_CHANNEL])
    print(f"{'channel':28} uploads  median  passing-views")
    for s in stats:
        print(f"{s[0]:28} {s[1]:7} {s[2]:7} {s[3]:6}")
    print(f"Shortlisted for review: {len(short)}")

    # 3. details
    for i, c in enumerate(short, 1):
        if not (DETAILS / f"{c['id']}.json").exists():
            print(f"  details {i}/{len(short)} {c['id']}", flush=True)
        c["details"] = video_details(c["id"])

    # 4. review file
    rows = []
    for c in short:
        d = c["details"]
        rows.append({"video_id": c["id"], "channel": c["channel"],
                     "title": c["title"], "views": c["views"],
                     "ratio": round(c["ratio"], 2),
                     "duration_min": round((c["duration"] or 0) / 60, 1),
                     "upload_date": d.get("upload_date"),
                     "language": d.get("language"), "ok": d.get("ok"),
                     "default_track": c["default_track"],
                     "description": (d.get("description") or "")[:600].replace("\n", " ")})
    pd.DataFrame(rows).to_csv(RAW / "review.csv", index=False, encoding="utf-8")

    # 5. apply judgments
    jpath = RAW / "judgments.csv"
    if not jpath.exists():
        print("No judgments.csv yet: judge review.csv, then rerun.")
        return
    judg = pd.read_csv(jpath, dtype=str).fillna("").set_index("video_id")
    unjudged = [c["id"] for c in short if c["id"] not in judg.index]
    if unjudged:
        print(f"  {len(unjudged)} shortlisted videos have no judgment (excluded): {unjudged[:10]}")

    kept = []
    per_channel = {}
    drops = {"judged_no": 0, "too_recent": 0, "not_english": 0, "unavailable": 0,
             "channel_cap": 0}
    for c in short:  # already sorted by ratio within each channel
        d = c["details"]
        if c["id"] not in judg.index:
            continue
        j = judg.loc[c["id"]]
        if str(j["keep"]).strip().lower() != "y":
            drops["judged_no"] += 1
            continue
        if not d.get("ok") or d.get("availability") not in (None, "public"):
            drops["unavailable"] += 1
            continue
        if not d.get("upload_date") or d["upload_date"] > CUTOFF:
            drops["too_recent"] += 1
            continue
        # YouTube's language tag is set by the uploader and is sometimes wrong
        # (e.g. an English lesson tagged "vi"); the judge can override it
        lang = (d.get("language") or "en").lower()
        forced = str(j.get("english_override", "")).strip().lower() == "y"
        if not lang.startswith("en") and not forced:
            drops["not_english"] += 1
            continue
        if per_channel.get(c["handle"], 0) >= MAX_PER_CHANNEL:
            drops["channel_cap"] += 1
            continue
        per_channel[c["handle"]] = per_channel.get(c["handle"], 0) + 1
        views = d.get("view_count") or c["views"]
        up = d["upload_date"]
        kept.append({
            "video_id": c["id"],
            "url": f"https://www.youtube.com/watch?v={c['id']}",
            "title": d.get("title") or c["title"],
            "channel": c["channel"],
            "duration_min": round((d.get("duration") or c["duration"]) / 60, 1),
            "views": views,
            "published": f"{up[:4]}-{up[4:6]}-{up[6:]}",
            "source": "channels_film",
            "evidence": f"{c['ratio']:.1f}x channel median ({int(c['median']):,} views), {views:,} views",
            "evidence_links": c["channel_url"],
            "track_guess": j["track_guess"],
            "teaches_reason": j["teaches_reason"],
        })
    out = pd.DataFrame(kept, columns=COLUMNS)
    out.to_csv(OUT, index=False, encoding="utf-8")
    print(f"Dropped: {drops}")
    print(f"Kept {len(out)} videos from {out['channel'].nunique()} channels -> {OUT}")
    print(out["track_guess"].value_counts().to_string())
    with pd.option_context("display.max_colwidth", 50, "display.width", 200):
        print(out[["title", "channel", "evidence"]].head(10).to_string(index=False))


if __name__ == "__main__":
    main()
