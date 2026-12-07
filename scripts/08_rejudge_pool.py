"""Re-judge earlier rejects under the widened "takes the viewer deeper" rule
(owner, 2026-12-06), to close the gap to 1000 videos.

Pools (only videos that were rejected for *not teaching*, never for failing
a mechanical check or a source's recommendation bar):
  - channels_film      judgments.csv keep=n      (details cached)
  - channels_edit_photo judgements.csv keep=n    (meta cached)
  - stackexchange      04c judgments teaches=false (ytdlp cached)
  - hackernews         04e judgments teaches=false: too many and mostly
                       off-topic, so Haiku sifts them first (sift_*.jsonl);
                       only those it flags go to Opus.

Writes judge batches to data/raw/rejudge/judge_batches/ (Opus) and
data/raw/rejudge/sift_batches/ (Haiku). With verdicts in
scripts/08_rejudge_judgments.json, writes
data/processed/sources/rejudged.csv with the videos that now qualify
(per-channel cap of 8 across the educator-channel sources still applies).

Usage:
    python scripts/08_rejudge_pool.py            # build sift + judge batches
    python scripts/08_rejudge_pool.py --after-sift   # also queue Haiku-flagged HN videos
"""
import argparse
import glob
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
WORK = RAW / "rejudge"
JB, JR = WORK / "judge_batches", WORK / "judge_results"
SB, SR = WORK / "sift_batches", WORK / "sift_results"
JUDG = ROOT / "scripts" / "08_rejudge_judgments.json"
OUT = ROOT / "data" / "processed" / "sources" / "rejudged.csv"
BATCH, SIFT_BATCH = 40, 200
CAP = 8


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def pool():
    items = {}
    fj = pd.read_csv(RAW / "channels_film" / "judgments.csv", dtype=str).fillna("")
    for v in fj[fj.keep.str.lower() == "n"].video_id:
        p = RAW / "channels_film" / "details" / f"{v}.json"
        if p.exists():
            d = load(p)
            if d.get("ok"):
                items[v] = ("channels_film", d)
    ej = pd.read_csv(RAW / "channels_edit_photo" / "judgements.csv", dtype=str).fillna("")
    for v in ej[ej.keep.str.lower() == "n"].video_id:
        p = RAW / "channels_edit_photo" / "meta" / f"{v}.json"
        if p.exists():
            items[v] = ("channels_edit_photo", load(p))
    for v, j in load(ROOT / "scripts" / "04c_stackexchange_judgments.json").items():
        p = RAW / "stackexchange" / "ytdlp" / f"{v}.json"
        if not j.get("teaches") and p.exists():
            d = load(p)
            if d.get("available"):
                items[v] = ("stackexchange", d)
    hn = {}
    for v, j in load(ROOT / "scripts" / "04e_hackernews_judgments.json").items():
        p = RAW / "hackernews" / "ytdlp" / f"{v}.json"
        if not j.get("teaches") and p.exists():
            hn[v] = ("hackernews", load(p))
    return items, hn


def row(v, d):
    return {"video_id": v, "title": d.get("title"), "channel": d.get("channel") or d.get("uploader"),
            "duration_min": round((d.get("duration") or 0) / 60, 1),
            "description": (d.get("description") or "")[:500], "what_people_said": ""}


def write(dirpath, prefix, rows, size):
    dirpath.mkdir(parents=True, exist_ok=True)
    for old in dirpath.glob(f"{prefix}_*.jsonl"):
        old.unlink()
    for i in range(0, len(rows), size):
        with open(dirpath / f"{prefix}_{i // size + 1:02d}.jsonl", "w", encoding="utf-8") as fh:
            for r in rows[i:i + size]:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return -(-len(rows) // size)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--after-sift", action="store_true")
    args = ap.parse_args()
    JR.mkdir(parents=True, exist_ok=True)
    SR.mkdir(parents=True, exist_ok=True)
    items, hn = pool()
    have = set(pd.read_csv(ROOT / "data/processed/candidates_other.csv").video_id) | \
        set(pd.read_csv(ROOT / "data/processed/candidates_reddit.csv").video_id)
    items = {v: x for v, x in items.items() if v not in have}
    hn = {v: x for v, x in hn.items() if v not in have}
    print("Pool:", pd.Series([s for s, _ in items.values()]).value_counts().to_dict(),
          f"+ hackernews {len(hn)} (to sift)")

    judged = load(JUDG) if JUDG.exists() else {}
    if not args.after_sift:
        n = write(SB, "sift", [row(v, d) for v, (_, d) in hn.items()], SIFT_BATCH)
        print(f"Haiku sift: {len(hn)} HN videos -> {n} batches in {SB.relative_to(ROOT)}")
    flagged = set()
    for f in glob.glob(str(SR / "*.json")):
        flagged |= {v for v, keep in load(f).items() if keep}
    hn_flagged = {v: hn[v] for v in flagged if v in hn}
    queue = {**items, **hn_flagged}
    if args.after_sift:  # second round: only the HN videos Haiku flagged
        need = [row(v, d) for v, (_, d) in hn_flagged.items() if v not in judged]
        n = write(JB, "rjhn", need, BATCH)
    else:
        need = [row(v, d) for v, (_, d) in items.items() if v not in judged]
        n = write(JB, "rj", need, BATCH)
    print(f"Haiku flagged {len(flagged)} HN videos; Opus queue: {len(need)} -> {n} batches in {JB.relative_to(ROOT)}")

    # apply verdicts
    other = pd.read_csv(ROOT / "data/processed/candidates_other.csv")
    per = other[other.sources.str.contains("Educator channels", na=False)].channel.value_counts().to_dict()
    rows = []
    for v, (src, d) in queue.items():
        j = judged.get(v)
        if not j or not j.get("qualifies"):
            continue
        chn = d.get("channel") or d.get("uploader")
        if src.startswith("channels") and per.get(chn, 0) >= CAP:
            continue
        per[chn] = per.get(chn, 0) + 1
        up = str(d.get("upload_date") or "")
        rows.append({"video_id": v, "url": f"https://www.youtube.com/watch?v={v}",
                     "title": d.get("title"), "channel": chn,
                     "duration_min": round((d.get("duration") or 0) / 60, 1),
                     "views": d.get("view_count") or d.get("views"),
                     "published": f"{up[:4]}-{up[4:6]}-{up[6:]}" if len(up) == 8 else up,
                     "source": src, "evidence": "re-judged under the widened depth rule (2026-12-07)",
                     "evidence_links": "", "track_guess": j.get("track"),
                     "teaches_reason": j.get("why_watch") or j.get("reason")})
    out = pd.DataFrame(rows)
    out.to_csv(OUT, index=False, encoding="utf-8")
    print(f"{len(out)} re-judged videos now qualify -> {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
