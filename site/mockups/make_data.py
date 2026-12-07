"""Pick real videos from videos.json for the design mockups -> data.js."""

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
videos = json.loads((HERE.parent / "src" / "data" / "videos.json").read_text(encoding="utf-8"))
by_score = sorted(videos, key=lambda v: (-v["score"], -(v["views"] or 0)))
used = set()


def slim(v):
    return {k: v[k] for k in ("id", "title", "channel", "track", "level", "sources")} | {
        "min": round(v["duration_min"]), "why": v["why_watch"] or v["note"],
        "year": v["published"][:4]}


def take(pool, n, one_per=None):
    out, seen = [], set()
    for v in pool:
        if v["id"] in used or (one_per and v[one_per] in seen):
            continue
        out.append(slim(v))
        used.add(v["id"])
        seen.add(v.get(one_per))
        if len(out) == n:
            break
    return out


counts = {}
for v in videos:
    counts[v["track"]] = counts.get(v["track"], 0) + 1

described = [v for v in by_score if v["why_watch"]]
data = {
    "total": len(videos),
    "tracks": sorted(({"name": k, "count": c} for k, c in counts.items()), key=lambda t: -t["count"]),
    "start": take([v for v in described if v["level"] == "beginner"], 6, one_per="track"),
    "path": [x for level in ("beginner", "intermediate", "advanced")
             for x in take([v for v in described if v["track"] == "editing" and v["level"] == level],
                           4)],
    "recent": take(sorted(videos, key=lambda v: v["published"], reverse=True), 6, one_per="channel"),
    "picks": take(described, 3, one_per="track"),
}
(HERE / "data.js").write_text("window.DATA = " + json.dumps(data, ensure_ascii=False, indent=1) + ";\n",
                              encoding="utf-8")
print({k: len(v) if isinstance(v, list) else v for k, v in data.items()})
for v in data["start"]:
    print(f"  {v['track']:16} {v['title'][:60]} | {v['channel']}")
