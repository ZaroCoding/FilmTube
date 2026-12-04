"""Step 1 (Collect): download Reddit posts and comments that link YouTube.

Pages through every post and comment of each subreddit via the Arctic Shift API
(https://github.com/ArthurHeitmann/arctic_shift), oldest first, and keeps only
items containing a youtube.com / youtu.be link.

Output (one JSON object per line):
    data/raw/reddit/<subreddit>_posts.jsonl
    data/raw/reddit/<subreddit>_comments.jsonl
Resume state (safe to interrupt at any time, just re-run):
    data/raw/reddit/state/<subreddit>_<kind>.json

Usage:
    python scripts/01_fetch_reddit.py                      # everything
    python scripts/01_fetch_reddit.py --subs colorists     # one subreddit
    python scripts/01_fetch_reddit.py --kinds posts        # posts only
    python scripts/01_fetch_reddit.py --estimate           # sizes only, no download
    python scripts/01_fetch_reddit.py --summary            # rows kept so far
"""

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

SUBREDDITS = [
    "Filmmakers", "cinematography", "editors", "photography", "videography",
    "AskPhotography", "postproduction", "VideoEditing", "colorists", "Screenwriting",
]
KINDS = ["posts", "comments"]

API = "https://arctic-shift.photon-reddit.com/api"
FIELDS = {
    # (no permalink field in the API; a post's link is https://redd.it/<id>)
    "posts": "id,author,title,selftext,url,created_utc,score,num_comments,subreddit",
    "comments": "id,author,body,created_utc,link_id,parent_id,score,subreddit",
}
TEXT_FIELDS = {"posts": ("url", "title", "selftext"), "comments": ("body",)}
YOUTUBE = re.compile(r"youtube(?:-nocookie)?\.com|youtu\.be", re.IGNORECASE)

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data" / "raw" / "reddit"
STATE_DIR = OUT_DIR / "state"
LOG_FILE = OUT_DIR / "fetch.log"

MIN_INTERVAL = 1.0        # seconds between requests (be polite: it's a free service)
MAX_RETRIES = 6           # per request, with exponential backoff 10s, 20s, 40s...
LOG_EVERY = 10            # pages

session = requests.Session()
session.headers["User-Agent"] = "FilmTube-collector/0.1 (student project)"
_last_request = 0.0


def log(msg):
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}"
    print(line, flush=True)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def day(ts):
    return datetime.fromtimestamp(int(ts), timezone.utc).strftime("%Y-%m-%d")


class GiveUp(Exception):
    pass


def api_get(path, params):
    """GET with pacing, 429 handling and exponential backoff. Returns parsed JSON."""
    global _last_request
    for attempt in range(MAX_RETRIES):
        wait = MIN_INTERVAL - (time.time() - _last_request)
        if wait > 0:
            time.sleep(wait)
        _last_request = time.time()
        problem = None
        try:
            r = session.get(f"{API}/{path}", params=params, timeout=180)
            if r.status_code == 429:
                reset = int(r.headers.get("X-RateLimit-Reset", "60") or 60)
                log(f"  rate limited, sleeping {reset + 1}s")
                time.sleep(reset + 1)
                continue
            body = r.json()
            if r.status_code == 200 and body.get("data") is not None:
                return body
            problem = f"HTTP {r.status_code}: {body.get('error') or 'no data'}"
            if r.status_code == 400:   # our request is wrong; retrying won't help
                raise SystemExit(f"Bad request to {path}: {problem}")
        except (requests.RequestException, ValueError) as e:
            problem = f"{type(e).__name__}: {e}"
        backoff = 10 * 2 ** attempt
        log(f"  {problem} -> retry in {backoff}s")
        params = {**params, "limit": 100}   # smaller pages are easier on the server
        time.sleep(backoff)
    raise GiveUp(f"{path} failed {MAX_RETRIES} times")


def load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def save_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)


def fetch(sub, kind, max_pages=None):
    out_path = OUT_DIR / f"{sub}_{kind}.jsonl"
    state_path = STATE_DIR / f"{sub}_{kind}.json"
    st = load_json(state_path, {"cursor": None, "ids_at_cursor": [], "done": False,
                                "pages": 0, "scanned": 0, "kept": 0})
    if st["done"]:
        log(f"r/{sub} {kind}: already complete ({st['kept']:,} kept), skipping")
        return

    # ids already written (guards against duplicates if we crashed mid-page)
    written = set()
    if out_path.exists():
        with open(out_path, encoding="utf-8") as f:
            written = {json.loads(line)["id"] for line in f if line.strip()}

    log(f"r/{sub} {kind}: " + (f"resuming from {day(st['cursor'])}" if st["cursor"]
                                else "starting from the beginning"))
    limit, pages_this_run = "auto", 0
    with open(out_path, "a", encoding="utf-8") as out:
        while True:
            params = {"subreddit": sub, "sort": "asc", "limit": limit, "fields": FIELDS[kind]}
            if st["cursor"] is not None:
                # 'after' is exclusive: step back 1s and drop items we've already seen
                params["after"] = st["cursor"] - 1
            items = api_get(f"{kind}/search", params)["data"]
            seen = set(st["ids_at_cursor"])
            new = [it for it in items if it["id"] not in seen]

            if not items:
                st["done"] = True
                save_json(state_path, st)
                log(f"r/{sub} {kind}: DONE - scanned {st['scanned']:,}, kept {st['kept']:,}")
                return
            if not new:
                # a whole page within one second (practically never): skip past it
                st["cursor"] += 1
                st["ids_at_cursor"] = []
                save_json(state_path, st)
                continue

            for it in new:
                if it["id"] in written:
                    continue
                text = " ".join(str(it.get(k) or "") for k in TEXT_FIELDS[kind])
                if YOUTUBE.search(text):
                    out.write(json.dumps(it, ensure_ascii=False) + "\n")
                    written.add(it["id"])
                    st["kept"] += 1
            out.flush()

            last = max(int(it["created_utc"]) for it in new)
            at_last = [it["id"] for it in items if int(it["created_utc"]) == last]
            st["ids_at_cursor"] = (list(seen | set(at_last)) if last == st["cursor"]
                                   else at_last)
            st["cursor"] = last
            st["pages"] += 1
            st["scanned"] += len(new)
            save_json(state_path, st)

            pages_this_run += 1
            if pages_this_run % LOG_EVERY == 0:
                log(f"r/{sub} {kind}: at {day(last)}  pages {st['pages']:,}  "
                    f"scanned {st['scanned']:,}  kept {st['kept']:,}")
            if max_pages and pages_this_run >= max_pages:
                log(f"r/{sub} {kind}: stopping after {max_pages} pages (--max-pages)")
                return


def estimate(subs):
    print(f"{'subreddit':16}{'posts':>12}{'comments':>12}   (counts from Arctic Shift, 2018 onward)")
    total = 0
    for sub in subs:
        row = []
        for kind in KINDS:
            try:
                data = api_get("time_series", {"key": f"r/{sub}/{kind}/count",
                                               "precision": "year"})["data"]
            except GiveUp:
                data = []
            n = sum(x["value"] for x in data)
            row.append(n)
            total += n
        print(f"{sub:16}{row[0]:>12,}{row[1]:>12,}")
    print(f"{'TOTAL':16}{total:>24,}")


def summary(subs):
    print(f"{'subreddit':16}{'posts':>8}{'comments':>10}{'total':>8}   date range        status")
    grand = 0
    for sub in subs:
        counts, dates, status = [], [], []
        for kind in KINDS:
            path = OUT_DIR / f"{sub}_{kind}.jsonl"
            n = 0
            if path.exists():
                with open(path, encoding="utf-8") as f:
                    for line in f:
                        if line.strip():
                            n += 1
                            dates.append(int(json.loads(line)["created_utc"]))
            counts.append(n)
            st = load_json(STATE_DIR / f"{sub}_{kind}.json", None)
            status.append("done" if st and st["done"] else
                          f"at {day(st['cursor'])}" if st and st["cursor"] else
                          "imported" if path.exists() else "not started")
        rng = f"{day(min(dates))}..{day(max(dates))}" if dates else "-"
        grand += sum(counts)
        print(f"{sub:16}{counts[0]:>8,}{counts[1]:>10,}{sum(counts):>8,}   {rng:22}"
              f"posts {status[0]}, comments {status[1]}")
    print(f"{'TOTAL':16}{grand:>26,}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--subs", nargs="+", default=SUBREDDITS)
    p.add_argument("--kinds", nargs="+", choices=KINDS, default=KINDS)
    p.add_argument("--max-pages", type=int, help="stop each subreddit/kind after N pages (testing)")
    p.add_argument("--estimate", action="store_true", help="show subreddit sizes and exit")
    p.add_argument("--summary", action="store_true", help="show rows kept so far and exit")
    args = p.parse_args()

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    if args.estimate:
        return estimate(args.subs)
    if args.summary:
        return summary(args.subs)

    try:
        for sub in args.subs:
            for kind in args.kinds:
                fetch(sub, kind, args.max_pages)
    except GiveUp as e:
        log(f"Giving up for now ({e}). Progress is saved - re-run the same command to resume.")
        sys.exit(2)
    except KeyboardInterrupt:
        log("Interrupted. Progress is saved - re-run the same command to resume.")
        sys.exit(130)
    summary(args.subs)


if __name__ == "__main__":
    main()
