"""Stage 3B extra source (2026-12-07): channels whose strength is building
*understanding* of the craft (film analysis, video essays, photographic
seeing), added to close the gap to 1000 videos.

Same bar as the other educator channels (04a): a video needs >= 2x the
channel's median views and >= 20,000 views, 3+ minutes, 6+ months old,
English, at most 8 per channel. Channels: data/raw/channels_understanding/
channels.csv. Listing and details reuse 04a's cached yt-dlp helpers.

Judging is by Opus 5.5 subagents with scripts/judge_depth_instructions.md;
verdicts live in scripts/04f_judgments.json.

Usage:
    python scripts/04f_channels_understanding.py   # list, shortlist, details,
                                                   # write judge batches, apply verdicts
"""
import importlib.util
import json
import statistics
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ch", ROOT / "scripts" / "04a_channels_film.py")
ch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ch)

RAW = ROOT / "data" / "raw" / "channels_understanding"
ch.LISTINGS = RAW / "listings"
ch.DETAILS = RAW / "details"
OUT = ROOT / "data" / "processed" / "sources" / "channels_understanding.csv"
JUDG = ROOT / "scripts" / "04f_judgments.json"
BATCH_DIR = RAW / "judge_batches"
RESULT_DIR = RAW / "judge_results"
BATCH_SIZE = 40


def main():
    for d in (ch.LISTINGS, ch.DETAILS, BATCH_DIR, RESULT_DIR):
        d.mkdir(parents=True, exist_ok=True)
    channels = pd.read_csv(RAW / "channels.csv")
    short = []
    for c in channels.itertuples():
        try:
            lst = ch.list_channel(c.handle)
        except Exception as exc:
            print(f"  ! {c.handle}: listing failed ({str(exc)[-120:]})")
            continue
        views = [e["views"] for e in lst["entries"] if e["views"] is not None]
        if not views:
            print(f"  ! {c.handle}: no view counts")
            continue
        med = statistics.median(views)
        cands = [{**e, "ratio": e["views"] / med, "median": med, "handle": c.handle,
                  "channel": lst["channel"] or c.channel, "channel_url": lst["channel_url"],
                  "default_track": c.default_track}
                 for e in lst["entries"]
                 if (e["views"] or 0) >= max(ch.MIN_VIEWS, ch.MIN_RATIO * med)
                 and (e["duration"] or 0) >= ch.MIN_SECONDS
                 and not ch.EXCLUDE_TITLE.search(e["title"] or "")]
        cands.sort(key=lambda x: -x["ratio"])
        print(f"  {c.handle:24} {len(lst['entries']):5} uploads, median {int(med):>9,}, "
              f"{len(cands)} pass the views bar")
        short.extend(cands[:ch.SHORTLIST_PER_CHANNEL])
    print(f"Shortlisted: {len(short)}; fetching details 3 at a time ...")
    with ThreadPoolExecutor(3) as pool:
        details = list(pool.map(lambda x: ch.video_details(x["id"]), short))
    for c, d in zip(short, details):
        c["details"] = d

    # keep only those passing the mechanical checks, then judge
    ok = []
    for c in short:
        d = c["details"]
        if not d.get("ok") or d.get("availability") not in (None, "public"):
            continue
        if not d.get("upload_date") or d["upload_date"] > ch.CUTOFF:
            continue
        if not (d.get("language") or "en").lower().startswith("en"):
            continue
        ok.append(c)
    judged = json.loads(JUDG.read_text(encoding="utf-8")) if JUDG.exists() else {}
    need = [c for c in ok if c["id"] not in judged]
    for old in BATCH_DIR.glob("*.jsonl"):
        old.unlink()
    for i in range(0, len(need), BATCH_SIZE):
        with open(BATCH_DIR / f"und_{i // BATCH_SIZE + 1:02d}.jsonl", "w", encoding="utf-8") as fh:
            for c in need[i:i + BATCH_SIZE]:
                fh.write(json.dumps({
                    "video_id": c["id"], "title": c["details"].get("title") or c["title"],
                    "channel": c["channel"],
                    "duration_min": round((c["duration"] or 0) / 60, 1),
                    "description": (c["details"].get("description") or "")[:500],
                    "what_people_said": f"{c['ratio']:.1f}x the channel's typical views"},
                    ensure_ascii=False) + "\n")
    print(f"{len(ok)} pass checks; {len(judged)} judged; {len(need)} need a verdict -> "
          f"{-(-len(need) // BATCH_SIZE)} batches in {BATCH_DIR.relative_to(ROOT)}")

    kept, per = [], {}
    for c in ok:
        j = judged.get(c["id"])
        if not j or not j.get("qualifies") or per.get(c["handle"], 0) >= ch.MAX_PER_CHANNEL:
            continue
        per[c["handle"]] = per.get(c["handle"], 0) + 1
        d = c["details"]
        v = d.get("view_count") or c["views"]
        up = d["upload_date"]
        kept.append({"video_id": c["id"], "url": f"https://www.youtube.com/watch?v={c['id']}",
                     "title": d.get("title") or c["title"], "channel": c["channel"],
                     "duration_min": round((d.get("duration") or c["duration"]) / 60, 1),
                     "views": v, "published": f"{up[:4]}-{up[4:6]}-{up[6:]}",
                     "source": "channels_understanding",
                     "evidence": f"{c['ratio']:.1f}x channel median ({int(c['median']):,} views), {v:,} views",
                     "evidence_links": c["channel_url"], "track_guess": j.get("track"),
                     "teaches_reason": j.get("why_watch") or j.get("reason")})
    out = pd.DataFrame(kept, columns=ch.COLUMNS)
    out.to_csv(OUT, index=False, encoding="utf-8")
    print(f"Kept {len(out)} videos from {out['channel'].nunique() if len(out) else 0} channels -> "
          f"{OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
