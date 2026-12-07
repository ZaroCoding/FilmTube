"""Stage 3B, source 2: YouTube videos recommended in Stack Exchange answers.

Sites: Photography (site=photo) and Video Production (site=avp).

Steps
1. Find every answer whose links point at YouTube, using the public Stack
   Exchange API search (q=url:youtu*), then fetch the full answer bodies
   (100 per request). Cached in data/raw/stackexchange/.
2. Pull YouTube video IDs out of each answer and apply the bar:
   linked in an answer that is accepted OR scored 5+, OR linked in 2+
   different answers by different people.
3. Check each passing video with yt-dlp (metadata only, never downloads):
   available, >= 3 min, English, published on/before 2026-06-06.
4. Apply Claude's "does it teach?" judgments from
   scripts/04c_stackexchange_judgments.json. Videos not yet judged are
   written to data/raw/stackexchange/to_judge.csv.
5. Write data/processed/sources/stackexchange.csv.

Re-runnable: API pages and yt-dlp results are cached; delete the cache files
to refresh. No API key needed (~300 requests/day without one; this uses ~40).
"""
import html
import json
import re
import subprocess
import sys
import time
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw" / "stackexchange"
YTDLP_CACHE = RAW / "ytdlp"
OUT = ROOT / "data" / "processed" / "sources" / "stackexchange.csv"
JUDGMENTS = Path(__file__).resolve().parent / "04c_stackexchange_judgments.json"
TO_JUDGE = RAW / "to_judge.csv"

API = "https://api.stackexchange.com/2.3"
SITES = ["photo", "avp"]
SEARCH_QUERIES = ["url:youtu*", "url:*youtube-nocookie*"]
CUTOFF = date(2026, 6, 6)  # published at least 6 months before 2026-12-06
MIN_SECONDS = 180

ID_RE = re.compile(
    r"(?:youtube(?:-nocookie)?\.com/(?:watch\?(?:[^\"'<>\s]*?(?:&amp;|&))?v=|embed/|shorts/|live/|v/)"
    r"|youtu\.be/)([A-Za-z0-9_-]{11})"
)

session = requests.Session()
session.headers["User-Agent"] = "FilmTube-collector/1.0"


def api_get(path, **params):
    """GET with backoff handling. Returns parsed JSON."""
    for attempt in range(5):
        r = session.get(f"{API}{path}", params=params, timeout=60)
        data = r.json()
        if "error_id" in data:
            if data.get("error_name") == "throttle_violation" and attempt < 4:
                time.sleep(30)
                continue
            raise RuntimeError(f"API error: {data}")
        if data.get("backoff"):
            time.sleep(int(data["backoff"]) + 1)
        print(f"    quota remaining: {data.get('quota_remaining')}")
        return data
    raise RuntimeError("API kept throttling")


def cached(path: Path, fetch):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    data = fetch()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return data


def get_filter():
    def fetch():
        d = api_get(
            "/filters/create",
            include="answer.body;answer.title;answer.link;answer.is_accepted;"
            "answer.question_id;answer.owner;answer.score;answer.creation_date",
            base="default",
            unsafe="false",
        )
        return d["items"][0]["filter"]

    return cached(RAW / "filter.json", fetch)


def search_answer_ids(site):
    ids = set()
    for q in SEARCH_QUERIES:
        page = 1
        while True:
            safe_q = re.sub(r"[^A-Za-z0-9]", "_", q)
            f = RAW / "search" / f"{site}_{safe_q}_p{page}.json"
            d = cached(f, lambda: api_get("/search/excerpts", site=site, q=q,
                                          pagesize=100, page=page, sort="creation"))
            for it in d["items"]:
                if it.get("item_type") == "answer":
                    ids.add(it["answer_id"])
            if not d.get("has_more"):
                break
            page += 1
    return sorted(ids)


def fetch_answers(site, ids, flt):
    answers = []
    for i in range(0, len(ids), 100):
        chunk = ids[i:i + 100]
        f = RAW / "answers" / f"{site}_{chunk[0]}_{chunk[-1]}_{len(chunk)}.json"
        d = cached(f, lambda: api_get("/answers/" + ";".join(map(str, chunk)),
                                      site=site, filter=flt, pagesize=100))
        answers.extend(d["items"])
    return answers


def collect():
    RAW.mkdir(parents=True, exist_ok=True)
    flt = get_filter()
    rows = []
    for site in SITES:
        print(f"[{site}] searching answers that link YouTube...")
        ids = search_answer_ids(site)
        answers = fetch_answers(site, ids, flt)
        print(f"[{site}] answers with a YouTube link: {len(answers)}")
        for a in answers:
            vids = sorted(set(ID_RE.findall(html.unescape(a.get("body", "")))))
            owner = a.get("owner", {})
            for v in vids:
                rows.append({
                    "site": site,
                    "video_id": v,
                    "answer_id": a["answer_id"],
                    "answer_link": a.get("link") or "",
                    "question_title": html.unescape(a.get("title", "")),
                    "score": a.get("score", 0),
                    "is_accepted": bool(a.get("is_accepted")),
                    "owner": str(owner.get("user_id") or owner.get("display_name") or "anon"),
                    "created": datetime.fromtimestamp(a["creation_date"], timezone.utc).date().isoformat(),
                })
    return pd.DataFrame(rows), {s: None for s in SITES}


def apply_bar(m):
    out = []
    for vid, g in m.groupby("video_id"):
        g = g.drop_duplicates(["site", "answer_id"])
        strong = g[(g.is_accepted) | (g.score >= 5)]
        n_people = g.owner.nunique()
        if len(strong) == 0 and not (len(g) >= 2 and n_people >= 2):
            continue
        parts = [f"{len(g)} answer{'s' if len(g) > 1 else ''}",
                 f"top score {g.score.max()}"]
        if g.is_accepted.any():
            parts.append("accepted")
        if n_people >= 2:
            parts.append(f"{n_people} different people")
        g = g.sort_values("score", ascending=False)
        out.append({
            "video_id": vid,
            "evidence": ", ".join(parts),
            "evidence_links": " | ".join(g.answer_link),
            "questions": " | ".join(g.question_title.unique()),
            "sites": ",".join(sorted(g.site.unique())),
        })
    return pd.DataFrame(out)


def ytdlp_meta(vid):
    f = YTDLP_CACHE / f"{vid}.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    url = f"https://www.youtube.com/watch?v={vid}"
    p = subprocess.run([sys.executable, "-m", "yt_dlp", "-J", "--skip-download",
                        "--no-playlist", "--no-warnings", url],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=180)
    if p.returncode != 0:
        err = (p.stderr or "").strip()
        transient = ("not a bot", "Unable to download", "Failed to extract", "Please sign in", "timed out")
        if any(t in err for t in transient):  # network/rate-limit: retry next run, don't cache
            time.sleep(20)
            return {"available": False, "error": "bot check (retry later)"}
        meta = {"available": False, "error": err[:300]}
    else:
        j = json.loads(p.stdout)
        meta = {"available": j.get("availability") in (None, "public", "unlisted"),
                "availability": j.get("availability"),
                "title": j.get("title"), "channel": j.get("channel") or j.get("uploader"),
                "duration": j.get("duration"), "views": j.get("view_count"),
                "upload_date": j.get("upload_date"), "language": j.get("language"),
                "description": (j.get("description") or "")[:1500],
                "categories": j.get("categories"), "tags": (j.get("tags") or [])[:20]}
    YTDLP_CACHE.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(meta), encoding="utf-8")
    return meta


def check(meta):
    """Return '' if it passes mechanical checks, else the reason."""
    if not meta.get("available"):
        return "unavailable"
    if meta.get("availability") not in (None, "public"):
        return f"not public ({meta.get('availability')})"
    if (meta.get("duration") or 0) < MIN_SECONDS:
        return "under 3 min"
    up = meta.get("upload_date")
    if not up or datetime.strptime(up, "%Y%m%d").date() > CUTOFF:
        return "too recent"
    lang = (meta.get("language") or "").lower()
    if lang and not lang.startswith("en"):
        return f"language {lang}"
    return ""


def main():
    m, _ = collect()
    print(f"\nVideo mentions: {len(m)}; distinct videos: {m.video_id.nunique()}")
    for site in SITES:
        s = m[m.site == site]
        print(f"  {site}: {s.answer_id.nunique()} answers, {s.video_id.nunique()} videos")
    bar = apply_bar(m)
    print(f"Videos passing the recommendation bar: {len(bar)}")

    rows, fails = [], defaultdict(int)
    for i, r in enumerate(bar.itertuples(), 1):
        meta = ytdlp_meta(r.video_id)
        why = check(meta)
        if why:
            fails[why.split(" (")[0]] += 1
            continue
        rows.append({**r._asdict(), **meta})
        if i % 25 == 0:
            print(f"  checked {i}/{len(bar)}")
    print(f"Passing yt-dlp checks: {len(rows)}; failures: {dict(fails)}")
    ok = pd.DataFrame(rows).drop(columns=["Index"], errors="ignore")

    judg = json.loads(JUDGMENTS.read_text(encoding="utf-8")) if JUDGMENTS.exists() else {}
    todo = ok[~ok.video_id.isin(judg.keys())]
    if len(todo):
        todo[["video_id", "title", "channel", "duration", "language", "questions",
              "description"]].to_csv(TO_JUDGE, index=False, encoding="utf-8")
        print(f"{len(todo)} videos still need a teaching judgment -> {TO_JUDGE}")
    elif TO_JUDGE.exists():
        TO_JUDGE.unlink()

    out = []
    for r in ok.itertuples():
        j = judg.get(r.video_id)
        if not j or not j.get("teaches"):
            continue
        out.append({
            "video_id": r.video_id,
            "url": f"https://www.youtube.com/watch?v={r.video_id}",
            "title": r.title, "channel": r.channel,
            "duration_min": round(r.duration / 60, 1),
            "views": r.views,
            "published": datetime.strptime(r.upload_date, "%Y%m%d").date().isoformat(),
            "source": "stackexchange",
            "evidence": r.evidence, "evidence_links": r.evidence_links,
            "track_guess": j["track"], "teaches_reason": j["reason"],
        })
    res = pd.DataFrame(out)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    res.to_csv(OUT, index=False, encoding="utf-8")
    judged_no = sum(1 for v in ok.video_id if v in judg and not judg[v].get("teaches"))
    print(f"\nJudged not teaching / off-topic: {judged_no}")
    print(f"Wrote {len(res)} videos -> {OUT}")
    if len(res):
        with pd.option_context("display.width", 200, "display.max_colwidth", 45):
            print(res[["title", "channel", "evidence", "track_guess"]].head(10).to_string())


if __name__ == "__main__":
    main()
