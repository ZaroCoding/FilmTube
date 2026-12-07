"""Stage 2, step 1: extract every YouTube mention from the Reddit downloads.

Reads data/raw/reddit/*.jsonl (posts and comments that link YouTube) and
writes:

  data/processed/mentions_all.csv   one row per (Reddit item, video), with
                                    `dropped` = why it was dropped (blank = kept)
                                    and `needs_label` = whether it must be labelled
  data/processed/label_batches/     batch files for the labelling subagents
                                    (only mentions that still need a label)

Drops (PLAN stage 2): deleted/removed authors, bots, and items with under
60 characters of their own text (links and markdown stripped). Self-promotion
is caught by the labels.

Only mentions of videos with 2+ distinct kept authors need a label: a video
with one recommender can never pass the Stage 3 gate, so labelling it is
wasted work. Mentions already in data/processed/labels.csv are skipped.

Usage:
    python scripts/02_extract_mentions.py                 # extract + stats
    python scripts/02_extract_mentions.py --test 200      # + 200-mention test batches
    python scripts/02_extract_mentions.py --batches 400   # + full batches of 400
"""

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw" / "reddit"
PROC = ROOT / "data" / "processed"
OUT = PROC / "mentions_all.csv"
LABELS = PROC / "labels.csv"
BATCH_DIR = PROC / "label_batches"

MIN_OWN_CHARS = 60
MAX_TEXT_CHARS = 1500  # what the labeller sees (long comments are trimmed)
SEED = 20261206

YT_ID = re.compile(
    r"(?:youtube(?:-nocookie)?\.com/(?:watch\?(?:[^\s\"'<>)\]]*?&(?:amp;)?)?v=|embed/|live/|"
    r"shorts/|v/)|youtu\.be/)([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])",
    re.I,
)
# old-style links such as watch?feature=player_detailpage&v=ID or watchfeature=...&v=ID
YT_ID_LOOSE = re.compile(r"youtube\.com/watch[^\s\"'<>)\]]*?[?&](?:amp;)?v=([A-Za-z0-9_-]{11})"
                         r"(?![A-Za-z0-9_-])", re.I)
URL = re.compile(r"https?://\S+|www\.\S+|\S+\.(?:com|be|org|net)/\S*", re.I)
MD_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
KNOWN_BOTS = {"automoderator", "youtubefactsbot", "video_descriptionbot", "timestamp_bot",
              "remindmebot", "converter-bot", "sneakpeekbot", "youtubot", "tweettranscriberbot",
              "nfcaaofficialrefballs", "savevideo", "stabbot", "gifreversingbot",
              "mentioned_videos", "_youtubot_", "video_link_bot", "linkfixerbot1"}
BOT_NAME = re.compile(r"(?:[-_]bot|Bot|BOT)\d*_?$")


def video_ids(text):
    return set(YT_ID.findall(text)) | set(YT_ID_LOOSE.findall(text))


def own_text(text):
    t = MD_LINK.sub(r"\1", text)
    t = URL.sub(" ", t)
    t = re.sub(r"[*_>#`~]|&amp;|&gt;|&lt;|&#x200B;", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def drop_reason(author, text):
    a = (author or "").strip()
    if a in ("", "[deleted]", "[removed]"):
        return "deleted author"
    if a.lower() in KNOWN_BOTS or BOT_NAME.search(a):
        return "bot"
    if len(own_text(text)) < MIN_OWN_CHARS:
        return f"under {MIN_OWN_CHARS} chars"
    return ""


def read_jsonl(path):
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                yield json.loads(line)


def extract():
    titles, rows = {}, []
    post_files = sorted(RAW.glob("*_posts.jsonl"))
    comment_files = sorted(RAW.glob("*_comments.jsonl"))
    for f in post_files:
        for p in read_jsonl(f):
            titles[p["id"]] = p.get("title") or ""
    for f in post_files:
        for p in read_jsonl(f):
            body = p.get("selftext") or ""
            if body in ("[deleted]", "[removed]"):
                body = ""
            full = f"{p.get('title') or ''}\n\n{body}".strip()
            ids = video_ids(f"{p.get('url') or ''} {body}")
            for vid in ids:
                rows.append(("post", p, vid, full, p.get("title") or ""))
    for f in comment_files:
        for c in read_jsonl(f):
            body = c.get("body") or ""
            if body in ("[deleted]", "[removed]"):
                continue
            thread = (c.get("link_id") or "").removeprefix("t3_")
            for vid in video_ids(body):
                rows.append(("comment", c, vid, body, titles.get(thread, "")))

    out = []
    for kind, d, vid, text, thread_title in rows:
        ts = int(d.get("created_utc") or 0)
        thread = d["id"] if kind == "post" else (d.get("link_id") or "").removeprefix("t3_")
        out.append({
            "mention_id": f"{d['id']}_{vid}",
            "video_id": vid, "kind": kind, "subreddit": d.get("subreddit"),
            "author": d.get("author"), "date": datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d"),
            "month": datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m"),
            "score": d.get("score"), "thread_title": thread_title,
            "permalink": f"https://www.reddit.com/r/{d.get('subreddit')}/comments/{thread}/"
                         + ("" if kind == "post" else f"_/{d['id']}/"),
            "text": text, "own_chars": len(own_text(text)),
            "dropped": drop_reason(d.get("author"), text),
        })
    df = pd.DataFrame(out).drop_duplicates("mention_id")
    kept = df[df.dropped == ""]
    authors = kept.groupby("video_id")["author"].nunique()
    multi = set(authors[authors >= 2].index)
    df["needs_label"] = (df.dropped == "") & df.video_id.isin(multi)
    return df, len(rows)


def write_batches(todo, size, prefix):
    BATCH_DIR.mkdir(parents=True, exist_ok=True)
    for old in BATCH_DIR.glob(f"{prefix}_*.jsonl"):
        old.unlink()
    n = 0
    for i in range(0, len(todo), size):
        part = todo.iloc[i:i + size]
        path = BATCH_DIR / f"{prefix}_{i // size + 1:03d}.jsonl"
        with open(path, "w", encoding="utf-8") as fh:
            for _, r in part.iterrows():
                fh.write(json.dumps({
                    "mention_id": r.mention_id, "subreddit": r.subreddit, "kind": r.kind,
                    "thread_title": r.thread_title, "video_id": r.video_id,
                    "text": r.text[:MAX_TEXT_CHARS]}, ensure_ascii=False) + "\n")
        n += 1
    print(f"Wrote {n} batch files ({prefix}_*.jsonl, up to {size} mentions each) to "
          f"{BATCH_DIR.relative_to(ROOT)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", type=int, default=0, help="write a random test sample of N mentions")
    ap.add_argument("--batches", type=int, default=0, help="write all unlabelled mentions in batches of N")
    args = ap.parse_args()

    df, raw_n = extract()
    df.to_csv(OUT, index=False, encoding="utf-8")
    print(f"{raw_n} YouTube links found -> {len(df)} distinct mentions of "
          f"{df.video_id.nunique()} videos; written to {OUT.relative_to(ROOT)}\n")
    print("Dropped:")
    print(df.dropped.replace("", "(kept)").value_counts().to_string())
    kept = df[df.dropped == ""]
    print(f"\nKept {len(kept)} mentions of {kept.video_id.nunique()} videos.")
    print(f"Videos with 2+ distinct kept authors: {df[df.needs_label].video_id.nunique()} "
          f"({df.needs_label.sum()} mentions need a label)")
    print("\nKept mentions by subreddit:")
    print(kept.subreddit.value_counts().to_string())

    done = set(pd.read_csv(LABELS).mention_id) if LABELS.exists() else set()
    todo = df[df.needs_label & ~df.mention_id.isin(done)]
    print(f"\nAlready labelled: {len(done)}; still to label: {len(todo)}")

    with pd.option_context("display.width", 200, "display.max_colwidth", 70):
        print("\nSample kept mentions:")
        print(kept.sample(5, random_state=1)[["subreddit", "date", "author", "video_id", "text"]]
              .assign(text=lambda x: x.text.str.replace("\n", " ").str[:70]).to_string(index=False))

    if args.test:
        sample = todo.sample(min(args.test, len(todo)), random_state=SEED)
        write_batches(sample, 50, "test")
    if args.batches:
        write_batches(todo.sample(frac=1, random_state=SEED), args.batches, "full")


if __name__ == "__main__":
    main()
