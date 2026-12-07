"""Stage 3B, source 1b: teaching channels about EDITING, COLOUR and PHOTOGRAPHY.

Inputs (hand-made, in data/raw/channels_edit_photo/):
    channels.csv     the chosen channels, with a one-line reason each
    judgements.csv   Claude's "does this teach something concrete?" verdict
                     for each shortlisted video (video_id, keep, track_guess,
                     teaches_reason). Missing videos are listed in
                     review_queue.csv so they can be judged.

What it does:
  1. Lists every channel's uploads with yt-dlp (metadata only, never downloads
     video). Cached in listings/<handle>.json.
  2. Applies the bar: views >= 2x the channel's median AND >= 20,000;
     at least 3 minutes; title not obviously gear/vlog/news/promo.
     The best 15 per channel (views / median) are shortlisted.
  3. Fetches full metadata for shortlisted videos (description, upload date,
     language). Cached in meta/<video_id>.json.
  4. Keeps videos published >= 6 months before 2026-12-06, English (or no
     language tag), and judged as teaching; at most 8 per channel.
  5. Writes data/processed/sources/channels_edit_photo.csv.

Usage:
    python scripts/04b_channels_edit_photo.py           # uses caches
    python scripts/04b_channels_edit_photo.py --refresh # re-list channels
"""

import argparse
import json
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw" / "channels_edit_photo"
LIST_DIR = RAW / "listings"
META_DIR = RAW / "meta"
CHANNELS = RAW / "channels.csv"
JUDGE = RAW / "judgements.csv"
QUEUE = RAW / "review_queue.csv"
OUT = ROOT / "data" / "processed" / "sources" / "channels_edit_photo.csv"

SOURCE = "channels_edit_photo"
CUTOFF = "2026-06-06"  # published at least 6 months before 2026-12-06
MIN_VIEWS = 20_000
MIN_RATIO = 2.0
MIN_SECONDS = 180
SHORTLIST_PER_CHANNEL = 15
MAX_PER_CHANNEL = 8

# Titles that are clearly not lessons (gear, vlogs, news, promos, trailers).
EXCLUDE = re.compile(
    r"unbox|hands[- ]on|first look|first impressions|\breview\b|"
    r"\bvlog\b|showreel|trailer|teaser|giveaway|black friday|cyber monday|"
    r"\bdeals?\b|\bsale\b|announc|\bnews\b|what'?s new|new features?|"
    r"\bupdate\b|\bNAB\b|\bIBC\b|\bCES\b|podcast|livestream|live stream|"
    r"\bQ ?& ?A\b|best cameras?|top \d+ (cameras?|lenses)|camera bag|"
    r"what'?s in my bag|gear (i|we) use|my (camera )?gear|i bought|i quit|"
    r"prank|reacts?|reaction",
    re.IGNORECASE,
)

YTDLP = [sys.executable, "-m", "yt_dlp", "--no-warnings", "--ignore-config"]


def run_json(args):
    out = subprocess.run(YTDLP + args, capture_output=True, text=True,
                         encoding="utf-8", errors="replace")
    if out.returncode != 0 or not out.stdout.strip():
        raise RuntimeError(out.stderr.strip().splitlines()[-1] if out.stderr.strip()
                           else "yt-dlp failed")
    return json.loads(out.stdout)


def channel_url(handle):
    return f"https://www.youtube.com/@{handle}"


def get_listing(handle, refresh):
    path = LIST_DIR / f"{handle}.json"
    if path.exists() and not refresh:
        return json.loads(path.read_text(encoding="utf-8"))
    print(f"  listing @{handle} ...", flush=True)
    d = run_json(["--flat-playlist", "-J", channel_url(handle) + "/videos"])
    data = {
        "handle": handle,
        "channel": d.get("channel") or d.get("uploader") or d.get("title"),
        "fetched": time.strftime("%Y-%m-%d"),
        "entries": [
            {"id": e.get("id"), "title": e.get("title"),
             "view_count": e.get("view_count"), "duration": e.get("duration")}
            for e in d.get("entries") or [] if e.get("id")
        ],
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    time.sleep(2)
    return data


META_KEEP = ("id", "title", "description", "upload_date", "language", "availability",
             "duration", "view_count", "channel", "channel_id", "channel_url",
             "channel_follower_count", "live_status", "categories", "tags", "age_limit")


def get_meta(vid):
    path = META_DIR / f"{vid}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    for attempt in range(3):
        try:
            d = run_json(["--skip-download", "-J",
                          f"https://www.youtube.com/watch?v={vid}"])
            meta = {k: d.get(k) for k in META_KEEP}
            break
        except RuntimeError as err:
            msg = str(err)
            if PERMANENT.search(msg):  # gone for good: remember it
                meta = {"id": vid, "error": msg}
                break
            # rate limit ("not a bot") or network hiccup: back off, don't cache
            print(f"  retry {vid} in {30 * (attempt + 1)}s: {msg[:80]}", flush=True)
            time.sleep(30 * (attempt + 1))
    else:
        return {"id": vid, "error": "temporary failure (not cached)"}
    path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    time.sleep(3)
    return meta


PERMANENT = re.compile(r"Video unavailable|Private video|removed|terminated|"
                       r"does not exist|members-only|confirm your age",re.IGNORECASE)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="re-list channel uploads")
    args = ap.parse_args()
    LIST_DIR.mkdir(parents=True, exist_ok=True)
    META_DIR.mkdir(parents=True, exist_ok=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)

    channels = pd.read_csv(CHANNELS)
    print(f"{len(channels)} channels in {CHANNELS.name}")

    # 1-2. list uploads and shortlist by the views bar
    shortlist, stats = [], []
    for ch in channels.itertuples():
        try:
            lst = get_listing(ch.handle, args.refresh)
        except RuntimeError as err:
            print(f"  !! @{ch.handle}: {err}")
            stats.append({"handle": ch.handle, "listed": 0, "error": str(err)})
            continue
        ents = [e for e in lst["entries"] if e["view_count"] is not None]
        if not ents:
            continue
        median = statistics.median(e["view_count"] for e in ents)
        passing = []
        for e in ents:
            ratio = e["view_count"] / median if median else 0
            if (ratio >= MIN_RATIO and e["view_count"] >= MIN_VIEWS
                    and (e["duration"] or 0) >= MIN_SECONDS
                    and not EXCLUDE.search(e["title"] or "")):
                passing.append({**e, "ratio": ratio, "median": median,
                                "handle": ch.handle, "channel_name": ch.name,
                                "channel_track": ch.track})
        passing.sort(key=lambda r: r["ratio"], reverse=True)
        shortlist += passing[:SHORTLIST_PER_CHANNEL]
        stats.append({"handle": ch.handle, "listed": len(lst["entries"]),
                      "median_views": int(median), "pass_views_bar": len(passing)})

    stats_df = pd.DataFrame(stats)
    print(f"\nVideos listed: {int(stats_df['listed'].sum())}; "
          f"pass views/length/title bar: {int(stats_df['pass_views_bar'].sum())}; "
          f"shortlisted: {len(shortlist)}")

    # 3. full metadata for the shortlist
    print("Fetching full metadata for shortlisted videos (cached) ...", flush=True)
    rows = []
    for i, s in enumerate(shortlist, 1):
        m = get_meta(s["id"])
        if i % 50 == 0:
            print(f"  {i}/{len(shortlist)}", flush=True)
        if m.get("error"):
            continue  # unavailable / private
        up = m.get("upload_date") or ""
        published = f"{up[:4]}-{up[4:6]}-{up[6:]}" if len(up) == 8 else ""
        lang = (m.get("language") or "").lower()
        rows.append({**s, "published": published, "language": lang,
                     "description": (m.get("description") or "")[:600],
                     "availability": m.get("availability"),
                     "live_status": m.get("live_status"),
                     "subscribers": m.get("channel_follower_count"),
                     "views": m.get("view_count") or s["view_count"]})
    df = pd.DataFrame(rows)
    df = df[(df["published"] != "") & (df["published"] <= CUTOFF)]
    df = df[(df["language"] == "") | df["language"].str.startswith("en")]
    df = df[df["availability"].isin([None, "public"]) | df["availability"].isna()]
    df = df[~df["live_status"].isin(["is_live", "is_upcoming"])]
    print(f"After date (<= {CUTOFF}), English and availability checks: {len(df)}")

    # 4. teaching judgement
    judged = pd.read_csv(JUDGE, dtype=str).fillna("") if JUDGE.exists() else \
        pd.DataFrame(columns=["video_id", "keep", "track_guess", "teaches_reason"])
    todo = df[~df["id"].isin(judged["video_id"])]
    if len(todo):
        todo[["id", "channel_name", "channel_track", "views", "ratio", "published",
              "title", "description"]].to_csv(QUEUE, index=False, encoding="utf-8")
        print(f"!! {len(todo)} videos still need a teaching judgement -> {QUEUE}")
    elif QUEUE.exists():
        QUEUE.unlink()

    keep = judged[judged["keep"].str.lower().isin(["y", "yes"])]
    df = df.merge(keep, left_on="id", right_on="video_id", how="inner")
    df = (df.sort_values("ratio", ascending=False)
            .groupby("handle", group_keys=False).head(MAX_PER_CHANNEL))

    # 5. output
    out = pd.DataFrame({
        "video_id": df["id"],
        "url": "https://www.youtube.com/watch?v=" + df["id"],
        "title": df["title"],
        "channel": df["channel_name"],
        "duration_min": (df["duration"] / 60).round(1),
        "views": df["views"].astype(int),
        "published": df["published"],
        "source": SOURCE,
        "evidence": [f"{r:.1f}x channel median, {v:,} views"
                     for r, v in zip(df["ratio"], df["views"].astype(int))],
        "evidence_links": "https://www.youtube.com/@" + df["handle"],
        "track_guess": [t or c for t, c in zip(df["track_guess"], df["channel_track"])],
        "teaches_reason": df["teaches_reason"],
    }).sort_values(["track_guess", "channel", "views"], ascending=[True, True, False])
    out.to_csv(OUT, index=False, encoding="utf-8")

    print(f"\nWrote {len(out)} videos to {OUT.relative_to(ROOT)}")
    print(out["track_guess"].value_counts().to_string())
    print("\nPer channel:")
    per = out.groupby("channel").size()
    stats_df["kept"] = stats_df["handle"].map(
        dict(zip(channels["handle"], channels["name"]))).map(per).fillna(0).astype(int)
    print(stats_df.to_string(index=False))
    print("\nSample rows:")
    with pd.option_context("display.width", 200, "display.max_colwidth", 60):
        print(out[["title", "channel", "evidence"]].head(10).to_string(index=False))


if __name__ == "__main__":
    main()
