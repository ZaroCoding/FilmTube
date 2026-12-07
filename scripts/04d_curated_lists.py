"""Stage 3B, source 3: expert-curated lists that name individual YouTube videos.

What it does (plain words):
  1. Reads the hand-made list of sources in data/raw/curated_lists/lists.csv
     (official educational playlists from film institutions, and editorial
     "best videos" articles from respected outlets).
  2. Downloads each playlist's contents (titles/ids only, via yt-dlp) and each
     article page, caching everything in data/raw/curated_lists/ so re-runs do
     not hit the sites again.
  3. Pulls every YouTube video id out of each list.
  4. Applies the bar: a video passes if it is named by 2+ independent
     publishers, OR it is in 1 official institution playlist and has 10k+ views.
  5. Looks up each surviving video's details with yt-dlp (metadata only, never
     downloads video) and keeps it only if it is available, >= 3 minutes,
     English, published >= 6 months before 2026-12-06, and teaches something
     (automatic word filter + a hand review file, review.csv).
  6. Writes data/processed/sources/curated_lists.csv.

Run:  .venv\\Scripts\\python.exe scripts\\04d_curated_lists.py
Options: --refresh   re-download playlists and pages (ignore cache)
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import re
import subprocess
import sys
import time
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw" / "curated_lists"
LISTS_CSV = RAW / "lists.csv"
REVIEW_CSV = RAW / "review.csv"          # hand review: video_id, decision, track, teaches_reason
PL_DIR = RAW / "playlists"
PAGE_DIR = RAW / "pages"
VID_DIR = RAW / "videos"
ITEMS_CSV = RAW / "list_items.csv"
CANDS_CSV = RAW / "candidates_all.csv"   # every video that met the bar, with pass/fail reason
OUT_DIR = ROOT / "data" / "processed" / "sources"
OUT_CSV = OUT_DIR / "curated_lists.csv"

TODAY = date(2026, 12, 6)
CUTOFF = date(2026, 6, 6)                # published at least 6 months ago
MIN_SECONDS = 180
MIN_VIEWS_SINGLE_OFFICIAL = 10_000
LOOKUP_PAUSE = 2  # seconds between YouTube lookups (be gentle)
PY = sys.executable
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120 Safari/537.36")

YT_RX = re.compile(
    r"(?:youtube(?:-nocookie)?\.com/(?:watch\?(?:[^\"'<>\s]*?&(?:amp;)?)?v=|embed/|live/|v/)"
    r"|youtu\.be/)([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])")
SHORTS_RX = re.compile(r"youtube\.com/shorts/([A-Za-z0-9_-]{11})")

# Titles with these words are not lessons (trailers, ceremonies, promos ...).
NOT_TEACHING_RX = re.compile(
    r"\b(trailer|teaser|red carpet|acceptance speech|wins? (?:the )?(?:oscar|best)|"
    r"announc|promo|commercial|sizzle|reel\b|showreel|highlights?\b|recap|"
    r"unboxing|now available|launch|introducing|first look|live ?stream|"
    r"opening night|gala|nominations?\b|nominees? luncheon|in memoriam|"
    r"press conference|apply now|applications? (?:are )?open|info session|"
    r"thank you|happy birthday|tribute|performs?\b|performance of|music video)\b",
    re.I)

TRACKS = ["cinematography", "lighting", "directing", "screenwriting", "editing",
          "colour", "sound", "photography", "film analysis", "producing"]

TRACK_WORDS = [
    ("colour", r"\b(colou?r grad|colou?rist|colou?r correct|grading|\blut\b|colou?r mode)"),
    ("sound", r"\b(sound|audio|mix(?:ing|er)|foley|score|compos(?:er|ing)|music)\b"),
    ("lighting", r"\b(light(?:ing)?|gaffer|lamp|skypanel)\b"),
    ("photography", r"\b(photograph(?:y|er)|portrait|lightroom|photoshop|street photo)\b"),
    ("editing", r"\b(edit(?:or|ing|s)?|cut(?:ting)?|montage|premiere pro|resolve|avid)\b"),
    ("screenwriting", r"\b(screenwrit|writ(?:er|ing|ers)|script|showrunner|story ?tell)"),
    ("cinematography", r"\b(cinematograph|\bdop?\b|director of photography|camera|lens|"
                       r"shot|framing|composition|asc\b|bsc\b)"),
    ("producing", r"\b(produc(?:er|ing)|financ|distribut|budget|festival strateg)"),
    ("directing", r"\b(direct(?:or|ing)|actors?|performance|blocking|rehears)"),
]


def log(*a):
    print(*a, flush=True)


# ---------------------------------------------------------------- collect
def fetch_playlist(row, refresh: bool) -> list[dict]:
    path = PL_DIR / f"{row.list_id}.json"
    if path.exists() and not refresh:
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        r = subprocess.run([PY, "-m", "yt_dlp", "--flat-playlist", "--skip-download",
                            "-J", row.url], capture_output=True, text=True,
                           encoding="utf-8")
        if r.returncode != 0 or not r.stdout.strip():
            log(f"   ! playlist failed: {row.list_id}: {r.stderr.strip()[-200:]}")
            return []
        data = json.loads(r.stdout)
        data = {"title": data.get("title"), "channel": data.get("channel"),
                "entries": [{k: e.get(k) for k in
                             ("id", "title", "duration", "view_count", "channel")}
                            for e in data.get("entries") or []]}
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        time.sleep(1)
    return [{"video_id": e["id"], "title_in_list": e.get("title"),
             "flat_duration": e.get("duration"), "flat_views": e.get("view_count")}
            for e in data["entries"] if e.get("id")]


def fetch_page(row, refresh: bool) -> list[dict]:
    path = PAGE_DIR / f"{row.list_id}.html"
    if path.exists() and not refresh:
        html = path.read_text(encoding="utf-8", errors="replace")
    else:
        try:
            r = requests.get(row.url, headers={"User-Agent": UA}, timeout=30)
            r.raise_for_status()
        except Exception as e:  # noqa: BLE001
            log(f"   ! page failed: {row.list_id}: {e}")
            return []
        html = r.text
        path.write_text(html, encoding="utf-8")
        time.sleep(2)  # be gentle
    ids = list(dict.fromkeys(YT_RX.findall(html)))
    # Shorts links are dropped (not single long-form videos).
    shorts = set(SHORTS_RX.findall(html))
    return [{"video_id": i, "title_in_list": None, "flat_duration": None,
             "flat_views": None} for i in ids if i not in shorts]


def collect(refresh: bool) -> pd.DataFrame:
    for d in (PL_DIR, PAGE_DIR, VID_DIR):
        d.mkdir(parents=True, exist_ok=True)
    lists = pd.read_csv(LISTS_CSV)
    rows = []
    for row in lists.itertuples():
        items = (fetch_playlist(row, refresh) if row.type == "official playlist"
                 else fetch_page(row, refresh))
        log(f"  {row.list_id:38s} {row.type:17s} {len(items):4d} videos")
        for it in items:
            rows.append({"list_id": row.list_id, "list_name": row.name,
                         "publisher": row.publisher, "type": row.type,
                         "track_hint": row.track_hint, "list_url": row.url, **it})
    items = pd.DataFrame(rows)
    items.to_csv(ITEMS_CSV, index=False, encoding="utf-8")
    return items


# ---------------------------------------------------------------- bar
def apply_bar(items: pd.DataFrame) -> pd.DataFrame:
    g = items.groupby("video_id")
    agg = pd.DataFrame({
        "publishers": g["publisher"].apply(lambda s: sorted(set(s))),
        "n_publishers": g["publisher"].nunique(),
        "official_publishers": g.apply(
            lambda d: sorted(set(d.loc[d["type"] == "official playlist", "publisher"]))),
        "list_names": g["list_name"].apply(lambda s: list(dict.fromkeys(s))),
        "list_urls": g["list_url"].apply(lambda s: list(dict.fromkeys(s))),
        "track_hints": g["track_hint"].apply(list),
        "flat_views": g["flat_views"].max(),
        "flat_duration": g["flat_duration"].max(),
        "title_in_list": g["title_in_list"].first(),
    }).reset_index()
    agg["n_official"] = agg["official_publishers"].str.len()
    multi = agg["n_publishers"] >= 2
    # Single official playlist: views are re-checked after the full lookup, but
    # drop obvious failures now using the playlist's own view/duration numbers.
    single = (agg["n_official"] >= 1) & ~multi
    ok_views = agg["flat_views"].isna() | (agg["flat_views"] >= MIN_VIEWS_SINGLE_OFFICIAL)
    ok_dur = agg["flat_duration"].isna() | (agg["flat_duration"] >= MIN_SECONDS)
    agg["bar"] = None
    agg.loc[multi, "bar"] = "2+ independent lists"
    agg.loc[single & ok_views & ok_dur, "bar"] = "1 official playlist + 10k views"
    return agg[agg["bar"].notna()].copy()


# ---------------------------------------------------------------- metadata
BLOCKED = {"streak": 0}
MAX_BLOCK_STREAK = 3  # after this many blocked lookups in a row, stop asking YouTube


def video_meta(vid: str) -> dict:
    path = VID_DIR / f"{vid}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    if BLOCKED["streak"] >= MAX_BLOCK_STREAK:
        return {"id": vid, "_error": "skipped: YouTube bot check active", "_transient": True}
    r = subprocess.run([PY, "-m", "yt_dlp", "--skip-download", "--no-playlist", "-J",
                        f"https://www.youtube.com/watch?v={vid}"],
                       capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0 or not r.stdout.strip():
        err = (r.stderr or "").strip().splitlines()
        meta = {"id": vid, "_error": err[-1][:300] if err else "unknown error"}
        # Do not cache transient failures (rate limits); do cache "unavailable".
        transient = any(w in meta["_error"].lower() for w in
                        ("429", "too many", "timed out", "connection", "sign in to confirm"))
        if transient:
            meta["_transient"] = True
            BLOCKED["streak"] += 1
            time.sleep(10)  # YouTube is throttling us: back off
            return meta
    else:
        BLOCKED["streak"] = 0
        time.sleep(LOOKUP_PAUSE)
        d = json.loads(r.stdout)
        meta = {k: d.get(k) for k in
                ("id", "title", "channel", "channel_id", "duration", "view_count",
                 "upload_date", "language", "availability", "live_status",
                 "categories", "tags", "description")}
        meta["description"] = (meta.get("description") or "")[:1500]
        auto = d.get("automatic_captions") or {}
        subs = d.get("subtitles") or {}
        meta["caption_langs"] = sorted({k.split("-")[0] for k in subs})
        # yt-dlp marks the original-language auto caption with "-orig"
        meta["orig_caption"] = sorted(k for k in auto if k.endswith("-orig"))
    path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return meta


def is_english(m: dict) -> bool:
    lang = (m.get("language") or "").lower()
    if lang:
        return lang.startswith("en")
    orig = m.get("orig_caption") or []
    if orig:
        return any(o.startswith("en") for o in orig)
    text = f"{m.get('title', '')} {m.get('description', '')[:300]}"
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return True
    ascii_share = sum(c.isascii() for c in letters) / len(letters)
    return ascii_share > 0.9


def guess_track(title: str, desc: str, hints: list[str]) -> str:
    text = f"{title} {desc[:400]}".lower()
    hint_counts = pd.Series(hints).value_counts()
    top_hint = hint_counts.index[0]
    for track, rx in TRACK_WORDS:
        if re.search(rx, title.lower()):
            return track
    if top_hint != "film analysis":
        return top_hint
    for track, rx in TRACK_WORDS:
        if re.search(rx, text):
            return track if track != "directing" else "film analysis"
    return top_hint


def auto_reason(title: str, track: str, lists: list[str]) -> str:
    where = lists[0].split(":")[0]
    what = {
        "cinematography": "how the cinematography and camera choices were made",
        "lighting": "practical lighting technique",
        "directing": "directing craft and decision-making on set",
        "screenwriting": "screenwriting craft: structure, character and process",
        "editing": "editing craft and workflow",
        "colour": "colour grading technique",
        "sound": "sound and music craft for film",
        "photography": "photography technique",
        "film analysis": "close analysis of how a film's form creates meaning",
        "producing": "how films get produced, financed and released",
    }[track]
    return f"Practitioners explain {what} ({where})."


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--workers", type=int, default=1)
    args = ap.parse_args()

    log("1) Collecting lists ...")
    items = collect(args.refresh)
    lists = pd.read_csv(LISTS_CSV)
    log(f"   {len(lists)} lists ({(lists.type == 'official playlist').sum()} official "
        f"playlists, {(lists.type == 'editorial article').sum()} editorial articles); "
        f"{len(items)} list entries, {items.video_id.nunique()} distinct videos")

    log("2) Applying the 'enough recommendations' bar ...")
    cand = apply_bar(items)
    log(f"   {len(cand)} videos meet the bar before checks "
        f"({(cand.bar == '2+ independent lists').sum()} in 2+ lists)")

    log(f"3) Looking up video details for {len(cand)} videos (cached) ...")
    metas = {}
    with cf.ThreadPoolExecutor(max_workers=args.workers) as ex:
        for i, m in enumerate(ex.map(video_meta, cand["video_id"]), 1):
            metas[m["id"]] = m
            if i % 100 == 0:
                log(f"   {i}/{len(cand)}")

    review = (pd.read_csv(REVIEW_CSV, dtype=str).fillna("") if REVIEW_CSV.exists()
              else pd.DataFrame(columns=["video_id", "decision", "track", "teaches_reason"]))
    review = review.set_index("video_id")

    out, status = [], []
    for c in cand.itertuples():
        m = metas.get(c.video_id, {})
        def fail(why):
            status.append({"video_id": c.video_id, "title": m.get("title") or c.title_in_list,
                           "bar": c.bar, "status": why, "lists": " | ".join(c.list_names)})
        if m.get("_transient"):
            fail("lookup blocked by YouTube, re-run later"); continue
        if m.get("_error"):
            fail("unavailable: " + m["_error"][:80]); continue
        if m.get("availability") not in (None, "public", "unlisted"):
            fail(f"not public ({m.get('availability')})"); continue
        if m.get("live_status") in ("is_live", "is_upcoming"):
            fail("live/upcoming"); continue
        dur = m.get("duration") or 0
        if dur < MIN_SECONDS:
            fail("shorter than 3 min"); continue
        views = m.get("view_count") or 0
        if c.bar.startswith("1 official") and views < MIN_VIEWS_SINGLE_OFFICIAL:
            fail("under 10k views"); continue
        up = m.get("upload_date")
        pub = datetime.strptime(up, "%Y%m%d").date() if up else None
        if not pub or pub > CUTOFF:
            fail("published less than 6 months ago"); continue
        if not is_english(m):
            fail("not English"); continue
        title = m.get("title") or ""
        rv = review.loc[c.video_id] if c.video_id in review.index else None
        if rv is not None and rv["decision"] == "drop":
            fail("hand review: " + (rv["teaches_reason"] or "does not teach")); continue
        if rv is None and NOT_TEACHING_RX.search(title):
            fail("title looks like a non-lesson (trailer/ceremony/promo)"); continue
        track = guess_track(title, m.get("description") or "", c.track_hints)
        reason = auto_reason(title, track, c.list_names)
        if rv is not None:
            track = rv["track"] or track
            reason = rv["teaches_reason"] or reason
        assert track in TRACKS, track
        if c.bar == "2+ independent lists":
            evidence = f"in {c.n_publishers} independent lists: " + " + ".join(c.publishers)
        else:
            evidence = (f"official playlist: {c.list_names[0]} ({c.official_publishers[0]}); "
                        f"{views:,} views")
        out.append({
            "video_id": c.video_id,
            "url": f"https://www.youtube.com/watch?v={c.video_id}",
            "title": title, "channel": m.get("channel"),
            "duration_min": round(dur / 60, 1), "views": views,
            "published": pub.isoformat(), "source": "curated_lists",
            "evidence": evidence, "evidence_links": " | ".join(c.list_urls),
            "track_guess": track, "teaches_reason": reason,
        })
        status.append({"video_id": c.video_id, "title": title, "bar": c.bar,
                       "status": "pass", "lists": " | ".join(c.list_names)})

    pd.DataFrame(status).to_csv(CANDS_CSV, index=False, encoding="utf-8")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    res = pd.DataFrame(out)
    res["_multi"] = res["evidence"].str.startswith("in ")
    res = (res.sort_values(["_multi", "views"], ascending=[False, False])
              .drop(columns="_multi"))
    res.to_csv(OUT_CSV, index=False, encoding="utf-8")

    st = pd.DataFrame(status)
    log("4) Results")
    log(st["status"].str.split(":").str[0].value_counts().to_string())
    log(f"\n   wrote {len(res)} videos to {OUT_CSV.relative_to(ROOT)}")
    log(res["track_guess"].value_counts().to_string())
    with pd.option_context("display.width", 200, "display.max_colwidth", 60):
        log(res[["title", "channel", "views", "evidence"]].head(15).to_string(index=False))


if __name__ == "__main__":
    main()
