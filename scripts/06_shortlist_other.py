"""Stage 3B, last step: shortlist the ~400 strongest other-source candidates.

Every source measures "recommended" differently (channel-median multiples,
Stack Exchange answer scores, Hacker News months, curated-list counts), so the
raw numbers can't be compared directly. Instead:

  1. Strength within source (0-1). Each video gets a raw strength from its own
     evidence, then a percentile rank among the videos of that same source.
     A video found by several sources keeps its best strength.
  2. Independent sources. The two educator-channel sources count as one
     ("Educator channels"), so a channel used by both agents (e.g. Thomas
     Flight) isn't double-counted.
  3. Score = independent sources + best strength. A video confirmed by two
     independent kinds of source always ranks above a single-source one.
  4. Pick down the ranking, skipping a video if its channel already has
     MAX_PER_CHANNEL picks or its track already has MAX_TRACK_SHARE of the
     shortlist, until TARGET videos are picked.

Writes data/processed/candidates_other.csv and a "Shortlist" sheet in
data/processed/other_sources.xlsx (run 05_merge_other_sources.py first).

Usage:
    python scripts/06_shortlist_other.py
"""

import math
import re
from pathlib import Path

import pandas as pd
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data" / "processed" / "sources"
XLSX = ROOT / "data" / "processed" / "other_sources.xlsx"
OUT = ROOT / "data" / "processed" / "candidates_other.csv"

# Owner, 2026-12-06: keep every video that passes the source rules (no cut).
# Set TARGET to a number to cut to that many again, with the caps below.
TARGET = None
MAX_PER_CHANNEL = 6
MAX_TRACK_SHARE = 0.25  # no track takes more than a quarter of the shortlist

GROUP = {"channels_film": "Educator channels", "channels_edit_photo": "Educator channels",
         "stackexchange": "Stack Exchange", "curated_lists": "Curated lists",
         "hackernews": "Hacker News", "channels_understanding": "Educator channels"}
TRACK_FIX = {"video production": "cinematography"}


def num(pattern, text, default=0.0):
    m = re.search(pattern, str(text).replace(",", ""))
    return float(m.group(1)) if m else default


def raw_strength(source, row):
    ev, views = str(row["evidence"]), row["views"] if pd.notna(row["views"]) else 0
    lv = math.log10(views + 10)
    if source.startswith("channels"):
        # how far above the channel's typical video, then reach
        return math.log(max(num(r"([\d.]+)x channel median", ev, 1), 1)) + 0.3 * lv
    if source == "stackexchange":
        answers = num(r"(\d+) answers?", ev, 1)
        top = num(r"top score (\d+)", ev)
        return 3 * answers + math.log1p(top) + (1 if "accepted" in ev else 0)
    if source == "curated_lists":
        lists = num(r"in (\d+) independent lists", ev, 1)
        return 3 * lists + 0.3 * lv
    if source == "hackernews":
        months = num(r"(\d+) months", ev)
        people = num(r"(\d+) people", ev)
        points = num(r"top story (\d+) points", ev)
        return 2 * months + people + points / 50
    return lv


def build():
    per_video = {}
    for f in sorted(SRC.glob("*.csv")):
        src = f.stem
        df = pd.read_csv(f, dtype={"video_id": str}).dropna(subset=["video_id"])
        df = df.drop_duplicates("video_id")
        df["raw"] = [raw_strength(src, r) for _, r in df.iterrows()]
        df["strength"] = df["raw"].rank(pct=True)
        for _, r in df.iterrows():
            v = per_video.setdefault(r["video_id"], {
                "video_id": r["video_id"], "url": f"https://www.youtube.com/watch?v={r['video_id']}",
                "title": r["title"], "channel": r["channel"], "duration_min": r["duration_min"],
                "views": r["views"], "published": r["published"],
                "track_guess": TRACK_FIX.get(r["track_guess"], r["track_guess"]),
                "teaches_reason": r["teaches_reason"], "groups": [], "evidence": [],
                "evidence_links": [], "strength": 0.0})
            # rejudged.csv rows count under the source they originally came from
            g = GROUP.get(r["source"] if src == "rejudged" else src, src)
            if g not in v["groups"]:
                v["groups"].append(g)
            v["evidence"].append(f"{g}: {r['evidence']}")
            if pd.notna(r["evidence_links"]):
                v["evidence_links"].append(str(r["evidence_links"]))
            v["strength"] = max(v["strength"], r["strength"])
            if pd.isna(v["views"]) or (pd.notna(r["views"]) and r["views"] > v["views"]):
                v["views"] = r["views"]
    df = pd.DataFrame(per_video.values())
    df["independent_sources"] = df["groups"].str.len()
    df["sources"] = df["groups"].str.join(" ; ")
    df["evidence"] = df["evidence"].str.join(" ; ")
    df["evidence_links"] = df["evidence_links"].str.join(" ; ")
    df["score"] = (df["independent_sources"] + df["strength"]).round(3)
    return df.drop(columns="groups").sort_values(
        ["score", "views"], ascending=False).reset_index(drop=True)


def select(df):
    if TARGET is None:
        df["status"] = "shortlisted"
        return df
    track_cap = int(TARGET * MAX_TRACK_SHARE)
    per_ch, per_tr, keep, why = {}, {}, [], {}
    for i, r in df.iterrows():
        ch, tr = r["channel"], r["track_guess"]
        if len(keep) >= TARGET:
            why[i] = "below cut-off"
        elif per_ch.get(ch, 0) >= MAX_PER_CHANNEL:
            why[i] = f"channel cap ({MAX_PER_CHANNEL})"
        elif per_tr.get(tr, 0) >= track_cap:
            why[i] = f"track cap ({track_cap})"
        else:
            keep.append(i)
            per_ch[ch] = per_ch.get(ch, 0) + 1
            per_tr[tr] = per_tr.get(tr, 0) + 1
            why[i] = "shortlisted"
    df["status"] = pd.Series(why)
    return df


def main():
    df = select(build())
    short = df[df.status == "shortlisted"].copy()
    short.insert(0, "rank", range(1, len(short) + 1))
    cols = ["rank", "video_id", "url", "title", "channel", "track_guess", "score",
            "independent_sources", "sources", "strength", "duration_min", "views",
            "published", "evidence", "evidence_links", "teaches_reason"]
    short = short[cols]
    short.to_csv(OUT, index=False, encoding="utf-8")

    left_out = df[df.status != "shortlisted"][
        ["video_id", "url", "title", "channel", "track_guess", "score", "sources", "status"]]
    with pd.ExcelWriter(XLSX, engine="openpyxl", mode="a", if_sheet_exists="replace") as xl:
        for name, part in (("Shortlist", short), ("Not shortlisted", left_out)):
            part.to_excel(xl, sheet_name=name, index=False)
            ws = xl.sheets[name]
            ws.freeze_panes = "A2"
            for cell in ws[1]:
                cell.font = Font(bold=True)
            widths = {"title": 60, "teaches_reason": 60, "evidence": 50, "url": 45,
                      "channel": 25, "sources": 30, "evidence_links": 40}
            for j, col in enumerate(part.columns, 1):
                ws.column_dimensions[get_column_letter(j)].width = widths.get(col, 13)
            c = list(part.columns).index("url") + 1
            for r in range(2, len(part) + 2):
                cell = ws.cell(row=r, column=c)
                cell.hyperlink = cell.value
                cell.font = Font(color="0563C1", underline="single")
        wb = xl.book
        wb.move_sheet("Shortlist", offset=-wb.index(wb["Shortlist"]))
        wb.active = 0

    print(f"{len(df)} distinct candidates -> {len(short)} shortlisted "
          f"(target {TARGET or 'all'}); written to {OUT.relative_to(ROOT)} and the "
          f"'Shortlist' sheet")
    print("\nWhy the rest were left out:")
    print(df[df.status != "shortlisted"].status.value_counts().to_string())
    print("\nShortlist by track:")
    print(short.track_guess.value_counts().to_string())
    print("\nShortlist by source (a video can count under several):")
    print(short.sources.str.split(" ; ").explode().value_counts().to_string())
    print(f"\nFound by 2+ independent sources: {(short.independent_sources > 1).sum()}")
    with pd.option_context("display.width", 220, "display.max_colwidth", 55):
        print("\nTop 15:")
        print(short.head(15)[["rank", "title", "channel", "track_guess", "sources"]].to_string(index=False))
        print("\nAround the cut-off (last 5 in, first 5 out):")
        print(short.tail(5)[["rank", "title", "channel", "score"]].to_string(index=False))
        print(df[df.status == "below cut-off"].head(5)[["title", "channel", "score"]].to_string(index=False))


if __name__ == "__main__":
    main()
