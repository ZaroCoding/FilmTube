"""Stage 3A: turn the labelled Reddit mentions into checked candidate videos.

Steps (every network answer cached in data/raw/youtube/, so reruns are free):
  1. From mentions_all.csv + labels.csv, keep videos with 2+ distinct people
     recommending them (recommendation / strong_recommendation), with their
     stats: distinct months, people, mentions, strong recommendations.
  2. yt-dlp metadata (never downloads media), 3 at a time: still available,
     embeddable, not a Short, 3+ minutes, English, published 6+ months ago.
  3. Write judging batches (title, channel, description, what Redditors said)
     to data/raw/youtube/judge_batches/ for the Opus judges.
  4. With verdicts in scripts/07_reddit_judgments.json, write
     data/processed/candidates_reddit.csv for every video that qualifies.

Usage:
    python scripts/07_reddit_candidates.py
"""

import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
PROC = ROOT / "data" / "processed"
YT_CACHE = ROOT / "data" / "raw" / "youtube" / "ytdlp"
HN_CACHE = ROOT / "data" / "raw" / "hackernews" / "ytdlp"
BATCH_DIR = ROOT / "data" / "raw" / "youtube" / "judge_batches"
RESULT_DIR = ROOT / "data" / "raw" / "youtube" / "judge_results"
JUDGMENTS = Path(__file__).resolve().parent / "07_reddit_judgments.json"
OUT = PROC / "candidates_reddit.csv"
CUTOFF = "2026-06-06"
BATCH_SIZE = 40
REC = {"recommendation", "strong_recommendation"}


def ytdlp(video_id):
    for d in (YT_CACHE, HN_CACHE):
        f = d / f"{video_id}.json"
        if f.exists():
            meta = json.loads(f.read_text(encoding="utf-8"))
            if d == YT_CACHE or "playable_in_embed" in meta or meta.get("error"):
                return meta
    cmd = [sys.executable, "-m", "yt_dlp", "-J", "--skip-download", "--no-warnings",
           "--no-playlist", f"https://www.youtube.com/watch?v={video_id}"]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=120)
    except subprocess.TimeoutExpired:
        return {"error": "timeout"}
    if p.returncode != 0:
        err = (p.stderr or "").strip().splitlines()
        meta = {"error": err[-1][:300] if err else "unknown"}
        if "Sign in to confirm" in meta["error"] or "429" in meta["error"]:
            return meta  # rate-limited: don't cache
    else:
        d = json.loads(p.stdout)
        meta = {k: d.get(k) for k in ("id", "title", "channel", "uploader", "duration",
                                      "view_count", "upload_date", "language", "availability",
                                      "playable_in_embed", "media_type", "categories")}
        meta["description"] = (d.get("description") or "")[:1500]
        meta["original_url"] = d.get("webpage_url")
        auto = d.get("automatic_captions") or {}
        meta["orig_caption_langs"] = [k for k in auto if k.endswith("-orig")]
    YT_CACHE.mkdir(parents=True, exist_ok=True)
    (YT_CACHE / f"{video_id}.json").write_text(json.dumps(meta), encoding="utf-8")
    time.sleep(1.0)
    return meta


def check(meta):
    if not meta or meta.get("error"):
        return "unavailable"
    if meta.get("availability") not in (None, "public", "unlisted"):
        return f"availability {meta.get('availability')}"
    if meta.get("playable_in_embed") is False:
        return "not embeddable"
    if "/shorts/" in (meta.get("original_url") or "") or meta.get("media_type") == "short":
        return "short"
    if (meta.get("duration") or 0) < 180:
        return "under 3 min"
    lang = (meta.get("language") or "").lower()
    orig = meta.get("orig_caption_langs") or []
    if (lang and not lang.startswith("en")) or (not lang and orig and
                                                 not any(o.startswith("en") for o in orig)):
        return "not English"
    up = meta.get("upload_date") or "99999999"
    if f"{up[:4]}-{up[4:6]}-{up[6:]}" > CUTOFF:
        return "too new"
    return None


def main():
    m = pd.read_csv(PROC / "mentions_all.csv")
    lab = pd.read_csv(PROC / "labels.csv")[["mention_id", "label"]]
    x = m[m.needs_label].merge(lab, on="mention_id")
    rec = x[x.label.isin(REC)]
    g = rec.groupby("video_id").agg(
        people=("author", "nunique"), months=("month", "nunique"),
        mentions=("mention_id", "count"),
        strong=("label", lambda s: int((s == "strong_recommendation").sum())),
        subreddits=("subreddit", lambda s: ", ".join(sorted(set(s)))),
        first=("date", "min"), last=("date", "max"))
    g = g[g.people >= 2].sort_values(["months", "people", "mentions"], ascending=False)
    print(f"1) {len(g)} Reddit videos have 2+ distinct people recommending them")

    todo = [v for v in g.index if not (YT_CACHE / f"{v}.json").exists()]
    print(f"2) yt-dlp checks: {len(g) - len(todo)} cached, fetching {len(todo)} (3 at a time) ...")
    with ThreadPoolExecutor(3) as pool:
        for i, _ in enumerate(pool.map(ytdlp, todo)):
            if (i + 1) % 50 == 0:
                print(f"   {i + 1}/{len(todo)}")
    metas, fails = {}, {}
    for v in g.index:
        meta = ytdlp(v)
        why = check(meta)
        if why:
            fails[why] = fails.get(why, 0) + 1
        else:
            metas[v] = meta
    print(f"   {len(metas)} pass; failures: {fails}")

    # what Redditors said about each surviving video (recommending mentions only)
    said = (rec[rec.video_id.isin(metas)].sort_values("score", ascending=False)
            .groupby("video_id")["text"].apply(
                lambda s: " || ".join(" ".join(str(t).split())[:220] for t in s.head(3))))
    BATCH_DIR.mkdir(parents=True, exist_ok=True)
    RESULT_DIR.mkdir(parents=True, exist_ok=True)
    judged = json.loads(JUDGMENTS.read_text(encoding="utf-8")) if JUDGMENTS.exists() else {}
    need = [v for v in metas if v not in judged]
    for old in BATCH_DIR.glob("reddit_*.jsonl"):
        old.unlink()
    for i in range(0, len(need), BATCH_SIZE):
        with open(BATCH_DIR / f"reddit_{i // BATCH_SIZE + 1:02d}.jsonl", "w", encoding="utf-8") as fh:
            for v in need[i:i + BATCH_SIZE]:
                meta = metas[v]
                fh.write(json.dumps({
                    "video_id": v, "title": meta.get("title"),
                    "channel": meta.get("channel") or meta.get("uploader"),
                    "duration_min": round((meta.get("duration") or 0) / 60, 1),
                    "description": (meta.get("description") or "")[:500],
                    "what_people_said": said.get(v, "")[:700]}, ensure_ascii=False) + "\n")
    print(f"3) {len(judged)} already judged; {len(need)} need a verdict -> "
          f"{-(-len(need) // BATCH_SIZE)} batch files in {BATCH_DIR.relative_to(ROOT)}")

    rows = []
    for v, meta in metas.items():
        j = judged.get(v)
        if not j or not j.get("qualifies"):
            continue
        s = g.loc[v]
        up = meta["upload_date"]
        ev = f"{s.months} months, {s.people} people, {s.mentions} mentions"
        if s.strong:
            ev += f", {s.strong} strong"
        links = " | ".join(rec[rec.video_id == v].sort_values("score", ascending=False)
                           .permalink.head(5))
        rows.append({
            "video_id": v, "url": f"https://www.youtube.com/watch?v={v}",
            "title": meta.get("title"), "channel": meta.get("channel") or meta.get("uploader"),
            "duration_min": round((meta.get("duration") or 0) / 60, 1),
            "views": meta.get("view_count"), "published": f"{up[:4]}-{up[4:6]}-{up[6:]}",
            "source": "reddit", "evidence": ev, "evidence_links": links,
            "subreddits": s.subreddits, "months": s.months, "people": s.people,
            "mentions": s.mentions, "kind": j.get("kind"), "track_guess": j.get("track"),
            "level": j.get("level"), "why_watch": j.get("why_watch"),
            "tags": ", ".join(j.get("tags") or []), "teaches_reason": j.get("reason")})
    out = pd.DataFrame(rows)
    if len(out):
        out = out.sort_values(["months", "people", "mentions"], ascending=False)
    out.to_csv(OUT, index=False, encoding="utf-8")
    rejected = sum(1 for v in metas if judged.get(v) and not judged[v].get("qualifies"))
    print(f"4) {len(out)} qualify, {rejected} judged not deep/relevant -> {OUT.relative_to(ROOT)}")
    if len(out):
        print(out.track_guess.value_counts().to_string())
        with pd.option_context("display.width", 200, "display.max_colwidth", 55):
            print(out.head(10)[["title", "channel", "evidence", "track_guess"]].to_string(index=False))


if __name__ == "__main__":
    main()
