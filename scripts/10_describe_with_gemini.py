"""Build step 1: Gemini writes level, why-watch and tags for videos without them.

Uses the same rules as the Opus judges (judge_depth_instructions.md) and sends
only public video details (title, channel, length, YouTube description).
Needs GEMINI_API_KEY in .env.

    python scripts/10_describe_with_gemini.py --test
        20 videos Opus already judged, on each model in MODELS, compared side
        by side -> data/processed/gemini_test.csv

    python scripts/10_describe_with_gemini.py --run MODEL[,FALLBACK,...]
        every video still without a description, plus those the Reddit judges
        rejected -> scripts/10_gemini_judgments.json (resumable: videos already
        in that file are skipped)
"""

import argparse
import json
import os
import random
import time
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
OUT = SCRIPTS / "10_gemini_judgments.json"
TEST_OUT = ROOT / "data" / "processed" / "gemini_test.csv"
MODELS = ["gemini-3.5-flash-lite", "gemini-3.5-flash"]
OPUS_FILES = ["04f_judgments.json", "08_rejudge_judgments.json", "07_reddit_judgments.json"]
BATCH = 20
FIELDS = ("qualifies", "kind", "track", "level", "why_watch", "tags", "reason")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def cached_details():
    """video_id -> (title, channel, description) from the collection caches."""
    found = {}
    for f in (ROOT / "data" / "raw").glob("*/*/*.json"):
        if len(f.stem) != 11 or f.stem in found:
            continue
        try:
            d = load(f)
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(d, dict) and d.get("description"):
            found[f.stem] = d
    return found


def line(video, details):
    d = details.get(video["id"], {})
    return json.dumps({
        "video_id": video["id"], "title": video["title"], "channel": video["channel"],
        "duration_min": video["duration_min"],
        "description": (d.get("description") or "")[:500], "what_people_said": "",
    }, ensure_ascii=False)


def ask(model, lines, tries=5):
    prompt = (SCRIPTS / "judge_depth_instructions.md").read_text(encoding="utf-8")
    prompt += "\nThere is no output file: reply with the JSON object only."
    body = {
        "systemInstruction": {"parts": [{"text": prompt}]},
        "contents": [{"parts": [{"text": "\n".join(lines)}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    for attempt in range(tries):
        r = requests.post(url, json=body, timeout=300,
                          headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]})
        if r.status_code in (429, 500, 503) and attempt < tries - 1:
            print(f"   {model}: busy or rate-limited ({r.status_code}), waiting ...")
            time.sleep(30 * (attempt + 1))
            continue
        if not r.ok:
            raise SystemExit(f"{model}: HTTP {r.status_code}\n{r.text[:800]}")
        parts = r.json()["candidates"][0]["content"]["parts"]
        return json.loads("".join(p.get("text", "") for p in parts if not p.get("thought")))


def valid(verdict):
    if not isinstance(verdict, dict) or not isinstance(verdict.get("qualifies"), bool):
        return False
    return not verdict["qualifies"] or bool(
        verdict.get("why_watch") and verdict.get("level") in ("beginner", "intermediate", "advanced"))


def test(videos, details):
    opus = {}
    for name in OPUS_FILES:
        opus.update(load(SCRIPTS / name))
    by_id = {v["id"]: v for v in videos}
    # rejected videos aren't on the site, so rebuild their basics from the cache
    for vid, j in opus.items():
        if vid not in by_id and not j.get("qualifies") and vid in details:
            d = details[vid]
            by_id[vid] = {"id": vid, "title": d.get("title"),
                          "channel": d.get("channel") or d.get("uploader"),
                          "duration_min": round((d.get("duration") or 0) / 60, 1)}
    rng = random.Random(7)
    pick = []
    for wanted, n in ((True, 14), (False, 6)):
        pool = sorted(v for v, j in opus.items() if j.get("qualifies") is wanted
                      and v in details and v in by_id and by_id[v]["title"])
        pick += rng.sample(pool, n)
    rows = [{"video_id": v, "title": by_id[v]["title"], "opus_keep": opus[v]["qualifies"],
             "opus_level": opus[v].get("level"), "opus_why": opus[v].get("why_watch")} for v in pick]
    for model in MODELS:
        try:
            got = ask(model, [line(by_id[v], details) for v in pick])
        except SystemExit as error:
            print(f"{model}: skipped, {str(error).splitlines()[0]}")
            continue
        short = model.replace("gemini-", "")
        for row in rows:
            j = got.get(row["video_id"], {})
            row[f"{short}_keep"] = j.get("qualifies")
            row[f"{short}_level"] = j.get("level")
            row[f"{short}_why"] = j.get("why_watch")
        both = [r for r in rows if r["opus_keep"] and r[f"{short}_keep"]]
        print(f"{model}: answered {sum(valid(got.get(v)) for v in pick)}/20 | "
              f"keep/drop same as Opus {sum(r[f'{short}_keep'] == r['opus_keep'] for r in rows)}/20 | "
              f"same level {sum(r[f'{short}_level'] == r['opus_level'] for r in both)}/{len(both)}")
    pd.DataFrame(rows).to_csv(TEST_OUT, index=False, encoding="utf-8-sig")
    print(f"-> {TEST_OUT.relative_to(ROOT)}")


def run(model, videos, details):
    models = model.split(",")
    reddit = load(SCRIPTS / "07_reddit_judgments.json")
    done = load(OUT) if OUT.exists() else {}
    todo = [v for v in videos if v["id"] not in done and
            (not v["why_watch"] or not reddit.get(v["id"], {"qualifies": True})["qualifies"])]
    print(f"{len(done)} already done, {len(todo)} to do with {model}")
    for i in range(0, len(todo), BATCH):
        part = todo[i:i + BATCH]
        got, used = None, None
        for name in models:  # if one model is busy, try the next
            try:
                got, used = ask(name, [line(v, details) for v in part], tries=2), name
                break
            except (SystemExit, requests.RequestException, ValueError, KeyError) as error:
                print(f"   {name} failed: {str(error).splitlines()[0][:150]}")
        if got is None:
            print("   batch skipped, run again to retry")
            time.sleep(60)
            continue
        for v in part:
            if valid(got.get(v["id"])):
                done[v["id"]] = {k: got[v["id"]].get(k) for k in FIELDS} | {"model": used}
        OUT.write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"   {min(i + BATCH, len(todo))}/{len(todo)} sent, {len(done)} saved")
        time.sleep(13)  # stay under 5 requests a minute
    kept = sum(j["qualifies"] for j in done.values())
    print(f"{len(done)} judged: {kept} keep, {len(done) - kept} suggested to drop -> {OUT.name}")


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--test", action="store_true")
    mode.add_argument("--run", metavar="MODEL")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env", encoding="utf-8-sig")
    if not os.environ.get("GEMINI_API_KEY"):
        raise SystemExit("GEMINI_API_KEY is empty in .env")
    videos = load(ROOT / "site" / "src" / "data" / "videos.json")
    details = cached_details()
    test(videos, details) if args.test else run(args.run, videos, details)


if __name__ == "__main__":
    main()
