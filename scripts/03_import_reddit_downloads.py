"""Step 1 (Collect): import subreddit files saved from the Arctic Shift download tool.

The owner downloads big subreddits by hand into data/raw/ as
    r_<subreddit>_posts.jsonl  /  r_<subreddit>_comments.jsonl
(several GB each). This script:
  1. Reports each file's state: finished, still downloading (the browser's
     .crswap temp file exists), or looks stuck (.crswap untouched for a while).
  2. For finished files, reads them line by line (constant memory) and keeps
     only posts/comments with a youtube.com / youtu.be link, writing them to
     data/raw/reddit/<subreddit>_<kind>.jsonl - the same format as
     01_fetch_reddit.py, so later steps don't care where rows came from.
  3. Remembers what it imported (size + modified time), so re-running only
     processes new or changed files. The big originals are never modified.

Usage:
    python scripts/03_import_reddit_downloads.py            # status + import
    python scripts/03_import_reddit_downloads.py --status   # status only
"""

import argparse
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
OUT_DIR = RAW / "reddit"
IMPORTS = OUT_DIR / "state" / "imports.json"

NAME = re.compile(r"^r_(?P<sub>.+)_(?P<kind>posts|comments)\.jsonl$")
YOUTUBE = re.compile(r"youtube(?:-nocookie)?\.com|youtu\.be", re.IGNORECASE)
KEEP = {  # same fields 01_fetch_reddit.py saves
    "posts": ("id", "author", "title", "selftext", "url", "created_utc", "score",
              "num_comments", "subreddit"),
    "comments": ("id", "author", "body", "created_utc", "link_id", "parent_id",
                 "score", "subreddit"),
}
TEXT = {"posts": ("url", "title", "selftext"), "comments": ("body",)}
STUCK_AFTER = 30 * 60  # seconds without the .crswap changing


def day(ts):
    return datetime.fromtimestamp(int(ts), timezone.utc).strftime("%Y-%m-%d")


def gb(n):
    return f"{n / 1e9:.2f} GB" if n >= 1e8 else f"{n / 1e6:.0f} MB"


def file_status(path):
    swap = path.with_name(path.name + ".crswap")
    if swap.exists():
        idle = time.time() - swap.stat().st_mtime
        if idle > STUCK_AFTER:
            return "STUCK?", f"no progress for {idle / 60:.0f} min - check that browser tab"
        return "downloading", "browser is still writing it"
    return "finished", ""


def import_file(path, kind):
    sub = NAME.match(path.name)["sub"]
    out_path = OUT_DIR / f"{sub}_{kind}.jsonl"
    tmp = out_path.with_suffix(".tmp")
    lines = kept = broken = 0
    first = last = None
    seen = set()
    start = time.time()
    with open(path, encoding="utf-8", errors="replace") as src, \
         open(tmp, "w", encoding="utf-8") as out:
        for line in src:
            lines += 1
            if lines % 1_000_000 == 0:
                print(f"    ...{lines:,} lines read, {kept:,} kept", flush=True)
            if "youtu" not in line.lower():      # fast pre-check, skips ~98% of lines
                continue
            try:
                it = json.loads(line)
            except ValueError:
                broken += 1
                continue
            text = " ".join(str(it.get(k) or "") for k in TEXT[kind])
            if not YOUTUBE.search(text) or it.get("id") in seen:
                continue
            seen.add(it["id"])
            row = {k: it.get(k) for k in KEEP[kind]}
            row["created_utc"] = int(float(row["created_utc"]))
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            kept += 1
            first = row["created_utc"] if first is None else min(first, row["created_utc"])
            last = row["created_utc"] if last is None else max(last, row["created_utc"])
    os.replace(tmp, out_path)
    return {"lines": lines, "kept": kept, "broken": broken,
            "first": first, "last": last, "seconds": round(time.time() - start)}


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--status", action="store_true", help="only show file states")
    args = p.parse_args()

    files = sorted((f for f in RAW.iterdir() if NAME.match(f.name)),
                   key=lambda f: f.name.lower())
    if not files:
        print("No r_<subreddit>_<posts|comments>.jsonl files in data/raw yet.")
        return
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    IMPORTS.parent.mkdir(parents=True, exist_ok=True)
    done = json.loads(IMPORTS.read_text()) if IMPORTS.exists() else {}

    print(f"{'file':38}{'size':>10}  state")
    todo = []
    for f in files:
        state, note = file_status(f)
        st = f.stat()
        sig = [st.st_size, int(st.st_mtime)]
        if state == "finished":
            if done.get(f.name, {}).get("sig") == sig:
                state, note = "finished", "already imported"
            else:
                todo.append(f)
                note = "will import" if not args.status else "ready to import"
        print(f"{f.name:38}{gb(st.st_size):>10}  {state:12} {note}")

    if args.status or not todo:
        if not todo:
            print("\nNothing new to import.")
        return

    print()
    for f in todo:
        kind = NAME.match(f.name)["kind"]
        print(f"Importing {f.name} ({gb(f.stat().st_size)})...", flush=True)
        r = import_file(f, kind)
        st = f.stat()
        done[f.name] = {"sig": [st.st_size, int(st.st_mtime)], **r}
        IMPORTS.write_text(json.dumps(done, indent=1))
        rng = f"{day(r['first'])}..{day(r['last'])}" if r["first"] else "-"
        print(f"  read {r['lines']:,} lines, kept {r['kept']:,} with YouTube links "
              f"({r['kept'] / max(r['lines'], 1):.1%}), {rng}, {r['seconds']}s"
              + (f", {r['broken']} unreadable lines skipped" if r["broken"] else ""))


if __name__ == "__main__":
    main()
