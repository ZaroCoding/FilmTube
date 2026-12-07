"""All videos from videos.json in a compact form for the clickable mockup -> full.js."""

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
videos = json.loads((HERE.parent / "src" / "data" / "videos.json").read_text(encoding="utf-8"))

slim = [{
    "id": v["id"], "title": v["title"], "channel": v["channel"], "track": v["track"],
    "level": v["level"], "min": round(v["duration_min"]), "views": v["views"],
    "date": v["published"], "why": v["why_watch"] or v["note"], "score": v["score"],
    "recs": [[r["source"], r["evidence"], r["links"][:3]] for r in v["recommendations"]],
} for v in videos]
slim.sort(key=lambda v: (-v["score"], -(v["views"] or 0)))

(HERE / "full.js").write_text("window.VIDEOS = " + json.dumps(slim, ensure_ascii=False) + ";\n",
                              encoding="utf-8")
print(len(slim), "videos -> full.js")
