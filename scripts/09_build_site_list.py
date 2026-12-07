"""Stage 4: build the website's video list from the two candidate tables.

Reads data/processed/candidates_reddit.csv and candidates_other.csv, merges
videos found in both (keeping all their evidence), and writes
site/src/data/videos.json. Videos marked "remove" in
data/processed/suggested_drops.csv (approved by the owner) are left out.

Order within a track uses the same idea as 06_shortlist_other.py:
score = number of independent sources (Reddit is one more) + the video's best
percentile strength inside any one source. For Reddit, strength is the rank by
distinct months, then distinct people, then total mentions.

Level, why-watch, tags and kind come from the judges' files. Videos that were
never given them get null / [] so the site can simply leave them out.

Stops with an error if a video has no title, track or ID.

Usage:
    python scripts/09_build_site_list.py
"""

import json
import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
PROC = ROOT / "data" / "processed"
SCRIPTS = ROOT / "scripts"
OUT = ROOT / "site" / "src" / "data" / "videos.json"
# later files win, so the Reddit verdict beats the others
JUDGMENTS = ["04f_judgments.json", "08_rejudge_judgments.json", "07_reddit_judgments.json"]


def text(value):
    return "" if pd.isna(value) else str(value).strip()


def links(value):
    return list(dict.fromkeys(re.findall(r"https?://[^\s|;]+", text(value))))


def load_details():
    """video_id -> level / why_watch / tags / kind / track from approving judges."""
    details = {}
    for name in JUDGMENTS:
        for vid, j in json.loads((SCRIPTS / name).read_text(encoding="utf-8")).items():
            if j.get("qualifies") and j.get("why_watch"):
                details[vid] = j
    # Gemini only fills the gaps, and never moves a video to another track
    gemini = json.loads((SCRIPTS / "10_gemini_judgments.json").read_text(encoding="utf-8"))
    for vid, j in gemini.items():
        if j.get("qualifies") and j.get("why_watch"):
            details.setdefault(vid, {**j, "track": None})
    return details


def record(row):
    return {
        "id": row["video_id"], "title": text(row["title"]), "channel": text(row["channel"]),
        "track": text(row["track_guess"]), "duration_min": float(row["duration_min"]),
        "views": None if pd.isna(row["views"]) else int(row["views"]),
        "published": text(row["published"])[:10], "note": text(row["teaches_reason"]),
        "sources": [], "recommendations": [], "strength": 0.0,
    }


def add(video, source, evidence, urls):
    video["sources"].append(source)
    video["recommendations"].append({"source": source, "evidence": evidence, "links": urls})


def main():
    videos = {}

    other = pd.read_csv(PROC / "candidates_other.csv", dtype={"video_id": str})
    for _, row in other.iterrows():
        v = videos.setdefault(row["video_id"], record(row))
        v["strength"] = float(row["strength"])
        parts = re.split(r" ; (?=(?:Educator channels|Stack Exchange|Curated lists|Hacker News): )",
                         text(row["evidence"]))
        all_links = links(row["evidence_links"])
        for source in text(row["sources"]).split(" ; "):
            evidence = " ; ".join(p.split(": ", 1)[1] for p in parts if p.startswith(source + ": "))
            site = {"Stack Exchange": "stackexchange.com", "Hacker News": "news.ycombinator.com"}.get(source)
            if site:
                urls = [u for u in all_links if site in u]
            elif source == "Educator channels":
                urls = [u for u in all_links if "youtube.com" in u and "playlist?" not in u]
            else:  # curated lists: web pages and official YouTube playlists
                urls = [u for u in all_links
                        if "playlist?" in u or not any(
                            s in u for s in ("stackexchange.com", "news.ycombinator.com", "youtube.com"))]
            add(v, source, evidence, urls)

    reddit = pd.read_csv(PROC / "candidates_reddit.csv", dtype={"video_id": str})
    reddit = reddit.sort_values(["months", "people", "mentions"]).reset_index(drop=True)
    for i, row in reddit.iterrows():
        v = videos.setdefault(row["video_id"], record(row))
        v["strength"] = max(v["strength"], (i + 1) / len(reddit))
        add(v, "Reddit", text(row["evidence"]), links(row["evidence_links"]))

    drops = pd.read_csv(PROC / "suggested_drops.csv")
    removed = {u.rsplit("/", 1)[1] for u in drops[drops.claude_says == "remove"].url}
    videos = {vid: v for vid, v in videos.items() if vid not in removed}
    print(f"left out, removal approved by the owner: {len(removed)}")

    details = load_details()
    for vid, v in videos.items():
        d = details.get(vid, {})
        v["track"] = d.get("track") or v["track"]
        v["level"] = d.get("level")
        v["kind"] = d.get("kind")
        v["why_watch"] = d.get("why_watch")
        v["tags"] = d.get("tags") or []
        v["score"] = round(len(v["sources"]) + v.pop("strength"), 3)

    broken = [v["id"] for v in videos.values() if not (v["id"] and v["title"] and v["track"])]
    if broken:
        raise SystemExit(f"{len(broken)} videos lack a title or track: {broken[:10]}")

    ordered = sorted(videos.values(), key=lambda v: (v["track"], -v["score"], -(v["views"] or 0)))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(ordered, ensure_ascii=False, indent=1), encoding="utf-8")

    df = pd.DataFrame(ordered)
    print(f"{len(df)} videos -> {OUT.relative_to(ROOT)}")
    print(f"with level and why-watch: {df.why_watch.notna().sum()}, without: {df.why_watch.isna().sum()}")
    print(f"without a channel name: {list(df[df.channel == ''].id)}")
    print(f"with no recommendation link: {sum(not any(r['links'] for r in v['recommendations']) for v in ordered)}")
    reject = {vid for vid, j in json.loads((SCRIPTS / '07_reddit_judgments.json').read_text(encoding='utf-8')).items()
              if not j.get("qualifies")}
    print(f"kept, but turned down by the Reddit depth judges: {len(reject & set(df.id))}")
    print("\nBy track:")
    print(df.track.value_counts().to_string())
    print("\nTop video in each track:")
    top = df.groupby("track").head(1)
    for _, v in top.iterrows():
        print(f"  {v.track:16} {v.title[:60]:60} | {v.channel} | {', '.join(v.sources)}")


if __name__ == "__main__":
    main()
