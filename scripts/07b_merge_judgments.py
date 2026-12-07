"""Collect Opus judges' verdicts (judge_depth_instructions.md format) into a
judgments file.

Reads <work>/judge_results/<batch>.json for every <work>/judge_batches/*.jsonl,
checks each covers every video in its batch with valid fields, and merges
them into the judgments file (existing verdicts, including Claude's review
overrides, are kept).

Usage:
    python scripts/07b_merge_judgments.py                       # Reddit (default)
    python scripts/07b_merge_judgments.py <work dir> <judgments.json>
e.g. python scripts/07b_merge_judgments.py data/raw/rejudge scripts/08_rejudge_judgments.json
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / (sys.argv[1] if len(sys.argv) > 2 else "data/raw/youtube")
BATCHES = WORK / "judge_batches"
RESULTS = WORK / "judge_results"
OUT = ROOT / sys.argv[2] if len(sys.argv) > 2 else Path(__file__).resolve().parent / "07_reddit_judgments.json"
TRACKS = {"cinematography", "lighting", "directing", "editing", "colour", "sound",
          "visual effects", "screenwriting", "photography", "film analysis", "producing"}


def main():
    judged = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    added, problems = 0, []
    for batch in sorted(BATCHES.glob("*.jsonl")):
        want = [json.loads(l)["video_id"] for l in batch.read_text(encoding="utf-8").splitlines() if l.strip()]
        res = RESULTS / f"{batch.stem}.json"
        if not res.exists():
            problems.append(f"{batch.stem}: no result file yet")
            continue
        try:
            got = json.loads(res.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            problems.append(f"{res.name}: invalid JSON ({e})")
            continue
        missing = [v for v in want if v not in got]
        if missing:
            problems.append(f"{res.name}: {len(missing)} missing")
        for v in want:
            j = got.get(v)
            if not isinstance(j, dict) or "qualifies" not in j:
                continue
            if j["qualifies"] and j.get("track") not in TRACKS:
                problems.append(f"{v}: unknown track {j.get('track')!r}")
            if v not in judged:
                judged[v] = j
                added += 1
    OUT.write_text(json.dumps(judged, indent=1, sort_keys=True, ensure_ascii=False), encoding="utf-8")
    yes = sum(1 for j in judged.values() if j.get("qualifies"))
    print(f"{len(judged)} verdicts ({added} new): {yes} qualify, {len(judged) - yes} don't")
    for p in problems:
        print("  ! " + p)


if __name__ == "__main__":
    main()
