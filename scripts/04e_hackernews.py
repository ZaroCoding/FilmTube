"""Stage 3B, source 4: Hacker News stories and comments linking YouTube videos
about the craft of filmmaking, cinematography, editing, VFX, sound and
photography (HackerTube style).

How it works (every network answer is cached in data/raw/hackernews/, so a
re-run with the same cache gives the same output and costs nothing):

  1. Discover. Ask the free HN Algolia search API for
       a) comments and stories whose text mentions YouTube *and* a craft term
          ("youtube cinematography", "youtu.be color grading", ...), and
       b) every story whose URL is a YouTube link (10+ points), keeping those
          whose title contains a craft term.
     Algolia returns at most 1000 hits per query, so a query with more hits is
     split into smaller date ranges until each slice fits.
  2. Count. For every YouTube video found in step 1, search HN for the video's
     ID to find *all* its mentions (not just those using a craft word).
  3. Bar. A video passes if it was linked in 2+ distinct calendar months, or by
     2+ distinct people, or is one story with 50+ points.
  4. Check. yt-dlp single-video metadata only (never downloads media): still
     available, not a Short, at least 3 minutes, English, published at least
     6 months before 2026-12-06.
  5. Judge. A hand-made verdict (JUDGEMENTS below, written by Claude after
     reading each title and description) says whether the video *teaches*
     something concrete about the craft, with a one-line reason and a track.

Usage:
    python scripts/04e_hackernews.py              # all steps
    python scripts/04e_hackernews.py --review     # also write review sheet of
                                                  # checked videos lacking a verdict
"""

import argparse
import html
import json
import re
import subprocess
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / "raw" / "hackernews"
Q_CACHE = CACHE / "algolia"
ID_CACHE = CACHE / "by_video_id"
YT_CACHE = CACHE / "ytdlp"
OUT = ROOT / "data" / "processed" / "sources" / "hackernews.csv"
REVIEW = CACHE / "review_unjudged.csv"

API = "https://hn.algolia.com/api/v1/search"
PAUSE = 0.25
START_TS = int(datetime(2007, 1, 1, tzinfo=timezone.utc).timestamp())
END_TS = int(datetime(2026, 12, 6, tzinfo=timezone.utc).timestamp())
CUTOFF = "2026-06-06"  # published on or before this = at least 6 months old

# Search terms. Broad words that mostly match talk about YouTube itself
# ("blocking", "director", "exposure", "premiere", "lighting", "animation",
# "framing", "montage", "lenses") were tried and dropped: thousands of
# off-topic hits.
TOPICS = [
    "cinematography", "cinematographer", "filmmaking", "film making", "filmmaker",
    "film editing", "video editing", "film editor", "movie editing", "color grading",
    "colour grading", "color grade", "color correction", "photography", "photographer",
    "camera lens", "film lighting", "film director", "directing actors", "screenplay",
    "screenwriting", "storyboard", "VFX", "visual effects", "special effects",
    "practical effects", "CGI", "compositing", "green screen", "chroma key",
    "sound design", "foley", "film sound", "stop motion", "film school", "film grain",
    "anamorphic", "depth of field", "aperture", "shot composition", "continuity editing",
    "film analysis", "video essay", "mise en scene", "film stock", "35mm", "Kubrick",
    "Deakins", "Walter Murch", "Every Frame a Painting", "Nerdwriter",
    "Lessons from the Screenplay", "Corridor Crew", "Captain Disillusion",
    "Filmmaker IQ", "Tony Zhou", "DaVinci Resolve", "Final Cut", "After Effects",
    "film camera", "movie camera", "camera operator", "steadicam", "matte painting",
    "motion capture", "how movies are made", "special effects film",
]
TOPIC_RE = re.compile(
    r"cinematograph|film ?mak|movie ?mak|filmmaker|editing|\bedit(or|s)?\b|colou?r grad|"
    r"colou?r correct|photograph|\blens|lighting|director|directing|screenplay|"
    r"screenwrit|storyboard|\bvfx\b|visual effects|special effects|practical effects|"
    r"\bcgi\b|compositing|green ?screen|chroma ?key|sound design|foley|animat|"
    r"stop.motion|film|movie|cinema|camera|anamorphic|depth of field|aperture|"
    r"exposure|composition|montage|video essay|mise.en.sc|kubrick|deakins|murch|"
    r"miniature|motion capture|\bshot\b|scene|matte paint",
    re.I,
)
YT_ID = re.compile(
    r"(?:youtube(?:-nocookie)?\.com/(?:watch\?(?:[^\s\"'<>]*?&(?:amp;)?)?v=|embed/|live/|"
    r"shorts/|v/)|youtu\.be/)([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])",
    re.I,
)

session = requests.Session()
session.headers["User-Agent"] = "filmtube-research/1.0"


# ---------------------------------------------------------------- Algolia ---
def algolia(params, cache_file):
    if cache_file.exists():
        return json.loads(cache_file.read_text(encoding="utf-8"))
    for attempt in range(12):
        try:
            r = session.get(API, params=params, timeout=60)
            if r.status_code == 200:
                data = r.json()
                slim = {"nbHits": data.get("nbHits", 0), "hits": [
                    {k: h.get(k) for k in ("objectID", "_tags", "author", "created_at_i",
                                           "points", "title", "url", "story_text",
                                           "comment_text", "story_id", "story_title")}
                    for h in data.get("hits", [])]}
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(json.dumps(slim), encoding="utf-8")
                time.sleep(PAUSE)
                return slim
            print(f"    HTTP {r.status_code}, retrying")
        except requests.RequestException as e:
            print(f"    {e.__class__.__name__}, retrying")
        time.sleep(min(60, 5 * (attempt + 1)))
    raise RuntimeError(f"Algolia failed for {params}")


def safe(s):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", s)[:120]


def sliced_search(query, tag, extra_filters="", restrict=None, lo=START_TS, hi=END_TS):
    """All hits for a query, splitting the date range while a slice has 1000+ hits."""
    nf = f"created_at_i>={lo},created_at_i<{hi}" + (f",{extra_filters}" if extra_filters else "")
    params = {"query": query, "tags": tag, "numericFilters": nf, "hitsPerPage": 1000,
              "typoTolerance": "false"}
    if restrict:
        params["restrictSearchableAttributes"] = restrict
    name = safe(f"{tag}_{query}_{restrict or ''}_{extra_filters}_{lo}_{hi}") + ".json"
    data = algolia(params, Q_CACHE / name)
    if data["nbHits"] > len(data["hits"]) and hi - lo > 86400 * 7:
        mid = (lo + hi) // 2
        return (sliced_search(query, tag, extra_filters, restrict, lo, mid)
                + sliced_search(query, tag, extra_filters, restrict, mid, hi))
    return data["hits"]


# ---------------------------------------------------------------- mentions ---
def text_of(h):
    parts = [h.get("url") or "", h.get("story_text") or "", h.get("comment_text") or ""]
    return html.unescape(" ".join(parts))


def mentions_in(h):
    tags = h.get("_tags") or []
    kind = "story" if "story" in tags else "comment" if "comment" in tags else None
    if kind is None or not h.get("author"):
        return []
    ids = set(YT_ID.findall(text_of(h)))
    url_ids = set(YT_ID.findall(html.unescape(h.get("url") or "")))
    out = []
    for vid in ids:
        out.append({
            "video_id": vid, "item_id": h["objectID"], "kind": kind,
            "author": h["author"], "ts": h["created_at_i"],
            "month": datetime.fromtimestamp(h["created_at_i"], timezone.utc).strftime("%Y-%m"),
            "points": (h.get("points") or 0) if kind == "story" and vid in url_ids else 0,
            "context": h.get("title") or h.get("story_title") or "",
        })
    return out


def discover():
    hits, nq = [], 0
    for term in TOPICS:
        for yt in ("youtube", "youtu.be"):
            for tag in ("comment", "story"):
                hits += sliced_search(f"{yt} {term}", tag)
                nq += 1
    # every YouTube-URL story with 10+ points; keep craft-titled ones
    url_stories = sliced_search("youtube", "story", "points>=10", restrict="url")
    url_stories += sliced_search("youtu.be", "story", "points>=10", restrict="url")
    nq += 2
    hits += [h for h in url_stories if TOPIC_RE.search(h.get("title") or "")]
    found = defaultdict(list)
    for h in hits:
        for m in mentions_in(h):
            found[m["video_id"]].append(m)
    return found, nq, len(hits)


def all_mentions(video_id):
    """Every HN item whose text contains this video ID."""
    params = {"query": video_id, "tags": "(story,comment)", "hitsPerPage": 1000,
              "typoTolerance": "false"}
    hits = algolia(params, ID_CACHE / f"{safe(video_id)}.json")["hits"]
    rows = {}
    for h in hits:
        for m in mentions_in(h):
            if m["video_id"] == video_id:
                rows[m["item_id"]] = m
    return list(rows.values())


# ---------------------------------------------------------------- yt-dlp ---
def ytdlp(video_id):
    f = YT_CACHE / f"{video_id}.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    cmd = [sys.executable, "-m", "yt_dlp", "-J", "--skip-download", "--no-warnings",
           "--no-playlist", f"https://www.youtube.com/watch?v={video_id}"]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=120)
    except subprocess.TimeoutExpired:
        return {"error": "timeout"}  # not cached; retried next run
    if p.returncode != 0:
        err = (p.stderr or "").strip().splitlines()
        meta = {"error": err[-1][:300] if err else "unknown"}
        if "Sign in to confirm" in meta["error"] or "429" in meta["error"]:
            return meta  # rate-limited: don't cache
    else:
        d = json.loads(p.stdout)
        meta = {k: d.get(k) for k in ("id", "title", "channel", "uploader", "duration",
                                      "view_count", "upload_date", "language",
                                      "availability", "categories", "tags", "is_live",
                                      "was_live", "media_type")}
        meta["description"] = (d.get("description") or "")[:1500]
        meta["original_url"] = d.get("webpage_url")
        auto = d.get("automatic_captions") or {}
        meta["orig_caption_langs"] = [k for k in auto if k.endswith("-orig")]
    YT_CACHE.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(meta), encoding="utf-8")
    time.sleep(1.0)
    return meta


def is_english(meta):
    lang = (meta.get("language") or "").lower()
    if lang:
        return lang.startswith("en")
    orig = meta.get("orig_caption_langs") or []
    if orig:
        return any(o.startswith("en") for o in orig)
    return True  # no signal: leave it to the human verdict


def check(meta):
    """Return None if the video passes the mechanical checks, else the reason."""
    if not meta or meta.get("error"):
        return "unavailable"
    if meta.get("availability") not in (None, "public", "unlisted"):
        return f"availability {meta.get('availability')}"
    if "/shorts/" in (meta.get("original_url") or "") or meta.get("media_type") == "short":
        return "short"
    if (meta.get("duration") or 0) < 180:
        return "under 3 min"
    if not is_english(meta):
        return "not English"
    up = meta.get("upload_date") or "99999999"
    if f"{up[:4]}-{up[4:6]}-{up[6:]}" > CUTOFF:
        return "too new"
    return None


# ---------------------------------------------------------------- verdicts ---
# scripts/04e_hackernews_judgments.json maps video_id ->
#   {"teaches": true/false, "track": ..., "reason": ...}
# Written by Claude after reading each checked video's title, channel,
# description and HN context (see review_unjudged.csv). Unlisted ids count as
# "not judged".
JUDGMENTS_FILE = Path(__file__).resolve().parent / "04e_hackernews_judgments.json"


def load_judgements():
    if not JUDGMENTS_FILE.exists():
        return {}
    raw = json.loads(JUDGMENTS_FILE.read_text(encoding="utf-8"))
    return {vid: ((j.get("track"), j.get("reason")) if j.get("teaches") else None)
            for vid, j in raw.items()}


JUDGEMENTS = load_judgements()


# ---------------------------------------------------------------- main ---
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--review", action="store_true")
    args = ap.parse_args()

    print("1) Discovering YouTube links in craft-related HN items ...")
    found, nq, nhits = discover()
    print(f"   {nq} queries, {nhits} matching HN items, "
          f"{sum(len(v) for v in found.values())} YouTube mentions, {len(found)} distinct videos")

    print("2) Looking up every HN mention of each video ...")
    todo = [v for v in sorted(found) if not (ID_CACHE / f"{safe(v)}.json").exists()]
    if todo:
        print(f"   fetching {len(todo)} uncached lookups, 6 at a time ...")
        with ThreadPoolExecutor(6) as pool:
            for i, _ in enumerate(pool.map(all_mentions, todo)):
                if (i + 1) % 250 == 0:
                    print(f"   fetched {i + 1}/{len(todo)}")
    stats = {}
    for i, vid in enumerate(sorted(found)):
        ms = {m["item_id"]: m for m in found[vid]}
        for m in all_mentions(vid):
            ms.setdefault(m["item_id"], m)
        ms = list(ms.values())
        stats[vid] = ms
        if (i + 1) % 250 == 0:
            print(f"   {i + 1}/{len(found)}")
    total_mentions = sum(len(v) for v in stats.values())
    print(f"   {total_mentions} mentions in total across {len(stats)} videos")

    print("3) Applying the bar (2+ months, or 2+ people, or a 50+ point story) ...")
    passing = {}
    for vid, ms in stats.items():
        months = {m["month"] for m in ms}
        people = {m["author"] for m in ms}
        top = max((m["points"] for m in ms), default=0)
        if len(months) >= 2 or len(people) >= 2 or top >= 50:
            passing[vid] = (ms, months, people, top)
    print(f"   {len(passing)} videos pass the bar")

    print("4) Checking each with yt-dlp (metadata only) ...")
    todo = [v for v in sorted(passing) if not (YT_CACHE / f"{v}.json").exists()]
    if todo:
        print(f"   fetching {len(todo)} uncached, 3 at a time ...")
        with ThreadPoolExecutor(3) as pool:
            for i, _ in enumerate(pool.map(ytdlp, todo)):
                if (i + 1) % 100 == 0:
                    print(f"   fetched {i + 1}/{len(todo)}")
    checked, fails = {}, defaultdict(int)
    for i, vid in enumerate(sorted(passing)):
        meta = ytdlp(vid)
        why = check(meta)
        if why:
            fails[why] += 1
        else:
            checked[vid] = meta
        if (i + 1) % 100 == 0:
            print(f"   {i + 1}/{len(passing)}")
    print(f"   {len(checked)} pass the checks; failures: {dict(fails)}")

    rows, unjudged, rejected = [], [], 0
    for vid, meta in checked.items():
        ms, months, people, top = passing[vid]
        if vid not in JUDGEMENTS:
            unjudged.append(vid)
            continue
        verdict = JUDGEMENTS[vid]
        if verdict is None:
            rejected += 1
            continue
        track, reason = verdict
        ev = f"{len(months)} months, {len(people)} people, {len(ms)} mentions"
        if top:
            ev += f", top story {top} points"
        ms_sorted = sorted(ms, key=lambda m: (-m["points"], m["ts"]))
        links = " | ".join(f"https://news.ycombinator.com/item?id={m['item_id']}"
                           for m in ms_sorted[:5])
        up = meta["upload_date"]
        rows.append({
            "video_id": vid, "url": f"https://www.youtube.com/watch?v={vid}",
            "title": meta.get("title"), "channel": meta.get("channel") or meta.get("uploader"),
            "duration_min": round((meta.get("duration") or 0) / 60, 1),
            "views": meta.get("view_count"), "published": f"{up[:4]}-{up[4:6]}-{up[6:]}",
            "source": "hackernews", "evidence": ev, "evidence_links": links,
            "track_guess": track, "teaches_reason": reason,
            "_rank": (len(months), len(people), len(ms)),
        })
    print(f"5) Verdicts: {len(rows)} teach the craft, {rejected} judged off-topic, "
          f"{len(unjudged)} not yet judged")

    if args.review or unjudged:
        rev = []
        for vid in unjudged:
            meta = checked[vid]
            ms, months, people, top = passing[vid]
            rev.append({"video_id": vid, "title": meta.get("title"),
                        "channel": meta.get("channel"), "months": len(months),
                        "people": len(people), "top": top,
                        "hn_context": " || ".join(sorted({m["context"] for m in ms}))[:300],
                        "description": (meta.get("description") or "")[:400].replace("\n", " ")})
        pd.DataFrame(rev).to_csv(REVIEW, index=False, encoding="utf-8")
        print(f"   review sheet: {REVIEW} ({len(rev)} rows)")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(rows)
    if len(df):
        df = df.sort_values("_rank", ascending=False).drop(columns="_rank")
    cols = ["video_id", "url", "title", "channel", "duration_min", "views", "published",
            "source", "evidence", "evidence_links", "track_guess", "teaches_reason"]
    df = df.reindex(columns=cols)
    df.to_csv(OUT, index=False, encoding="utf-8")
    print(f"\nWrote {len(df)} videos to {OUT}")
    if len(df):
        with pd.option_context("display.width", 200, "display.max_colwidth", 60):
            print(df[["title", "channel", "evidence", "track_guess"]].head(10).to_string(index=False))


if __name__ == "__main__":
    main()
