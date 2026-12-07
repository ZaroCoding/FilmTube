"""Stage 2, step 2: collect the subagents' labels into data/processed/labels.csv.

Reads every data/processed/label_results/<batch>.json, checks it against its
input batch in data/processed/label_batches/ (every mention labelled, labels
valid), and adds new labels to labels.csv, the cache that later runs reuse.
Batches with missing or invalid answers are reported so they can be redone.

Usage:
    python scripts/02b_merge_labels.py               # merge all result files
    python scripts/02b_merge_labels.py --show 20     # also show N random labels
"""

import argparse
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
PROC = ROOT / "data" / "processed"
BATCHES = PROC / "label_batches"
RESULTS = PROC / "label_results"
LABELS = PROC / "labels.csv"
MENTIONS = PROC / "mentions_all.csv"
VALID = {"strong_recommendation", "recommendation", "neutral", "joke", "criticism",
         "self_promo"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", type=int, default=0)
    args = ap.parse_args()

    have = pd.read_csv(LABELS) if LABELS.exists() else pd.DataFrame(
        columns=["mention_id", "label", "reason", "batch"])
    new, problems = [], []
    for res in sorted(RESULTS.glob("*.json")):
        batch = BATCHES / f"{res.stem}.jsonl"
        if not batch.exists():
            problems.append(f"{res.name}: no matching batch file")
            continue
        want = [json.loads(l)["mention_id"] for l in batch.read_text(encoding="utf-8").splitlines() if l.strip()]
        try:
            got = json.loads(res.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            problems.append(f"{res.name}: not valid JSON ({e})")
            continue
        got = {g.get("mention_id"): g for g in got if isinstance(g, dict)}
        missing = [m for m in want if m not in got]
        bad = [m for m in want if m in got and got[m].get("label") not in VALID]
        if missing or bad:
            problems.append(f"{res.name}: {len(missing)} missing, {len(bad)} invalid labels")
        for m in want:
            g = got.get(m)
            if g and g.get("label") in VALID:
                new.append({"mention_id": m, "label": g["label"],
                            "reason": g.get("reason", ""), "batch": res.stem})
    new = pd.DataFrame(new, columns=["mention_id", "label", "reason", "batch"])
    added = new[~new.mention_id.isin(have.mention_id)]
    labels = pd.concat([have, added], ignore_index=True).drop_duplicates("mention_id")
    labels.to_csv(LABELS, index=False, encoding="utf-8")

    print(f"Labels cache: {len(labels)} (added {len(added)} now) -> {LABELS.relative_to(ROOT)}")
    for p in problems:
        print("  ! " + p)
    print("\nLabel counts:")
    print(labels.label.value_counts().to_string())

    if args.show:
        m = pd.read_csv(MENTIONS, usecols=["mention_id", "subreddit", "thread_title", "text",
                                           "permalink"])
        s = labels.merge(m, on="mention_id").sample(min(args.show, len(labels)), random_state=7)
        for i, r in enumerate(s.itertuples(), 1):
            text = " ".join(str(r.text).split())[:280]
            print(f"\n{i}. [{r.label}] r/{r.subreddit} | thread: {str(r.thread_title)[:80]}")
            print(f"   text: {text}")
            print(f"   why: {r.reason}")


if __name__ == "__main__":
    main()
