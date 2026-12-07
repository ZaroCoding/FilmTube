"""Stage 3B: merge the other-source videos into one Excel sheet.

Reads every data/processed/sources/<source>.csv written by the 04*_ scripts,
merges videos found by more than one source (keeping all their evidence),
and writes data/processed/other_sources.xlsx with:
  - "All videos": one row per video, clickable YouTube link, sorted so videos
    backed by more sources come first, then by views.
  - one sheet per source, as that source reported it.
  - "Summary": counts per source and per track.

Usage:
    python scripts/05_merge_other_sources.py
"""

from pathlib import Path

import pandas as pd
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data" / "processed" / "sources"
OUT = ROOT / "data" / "processed" / "other_sources.xlsx"
COLS = ["video_id", "url", "title", "channel", "duration_min", "views", "published",
        "source", "evidence", "evidence_links", "track_guess", "teaches_reason"]
LABELS = {"channels_film": "Educator channels (film)",
          "channels_edit_photo": "Educator channels (edit-colour-photo)",
          "stackexchange": "Stack Exchange", "curated_lists": "Curated lists",
          "hackernews": "Hacker News",
          "channels_understanding": "Educator channels (film understanding)"}
# rejudged.csv rows keep their original source in the "source" column.


def load():
    frames = {}
    for f in sorted(SRC.glob("*.csv")):
        df = pd.read_csv(f, dtype={"video_id": str})
        missing = [c for c in COLS if c not in df.columns]
        if missing:
            print(f"  ! {f.name}: missing columns {missing}; filled blank")
        df = df.reindex(columns=COLS)
        df = df.dropna(subset=["video_id"]).drop_duplicates("video_id")
        df["url"] = "https://www.youtube.com/watch?v=" + df["video_id"]
        frames[f.stem] = df
        print(f"  {f.name}: {len(df)} videos")
    return frames


def merge(frames):
    rows = pd.concat(frames.values(), ignore_index=True)
    rows["source"] = rows["source"].map(lambda s: LABELS.get(s, s))
    join = lambda s: " ; ".join(dict.fromkeys(str(x) for x in s if pd.notna(x) and str(x)))
    first = lambda s: next((x for x in s if pd.notna(x) and str(x)), None)
    agg = rows.groupby("video_id", sort=False).agg(
        url=("url", first), title=("title", first), channel=("channel", first),
        duration_min=("duration_min", first), views=("views", "max"),
        published=("published", first), n_sources=("source", "nunique"),
        sources=("source", join), evidence=("evidence", join),
        evidence_links=("evidence_links", join), track_guess=("track_guess", first),
        teaches_reason=("teaches_reason", first)).reset_index()
    agg = agg.sort_values(["n_sources", "views"], ascending=[False, False])
    agg.insert(0, "rank", range(1, len(agg) + 1))
    return agg


def style(ws, df, link_col="url"):
    ws.freeze_panes = "A2"
    for cell in ws[1]:
        cell.font = Font(bold=True)
    widths = {"title": 60, "teaches_reason": 60, "evidence": 40, "evidence_links": 40,
              "url": 45, "channel": 25, "sources": 30}
    for i, col in enumerate(df.columns, 1):
        ws.column_dimensions[get_column_letter(i)].width = widths.get(col, 14)
    if link_col in df.columns:
        c = list(df.columns).index(link_col) + 1
        for r in range(2, len(df) + 2):
            cell = ws.cell(row=r, column=c)
            if cell.value:
                cell.hyperlink = cell.value
                cell.font = Font(color="0563C1", underline="single")


def main():
    print("Reading source files:")
    frames = load()
    if not frames:
        raise SystemExit(f"No source CSVs found in {SRC}")
    allv = merge(frames)
    summary = pd.DataFrame(
        [(LABELS.get(k, k), len(v)) for k, v in frames.items()] +
        [("Distinct videos (all sources)", len(allv)),
         ("Found by 2+ sources", int((allv.n_sources > 1).sum()))],
        columns=["what", "videos"])
    tracks = allv["track_guess"].fillna("unknown").value_counts().rename_axis("track").reset_index(name="videos")

    with pd.ExcelWriter(OUT, engine="openpyxl") as xl:
        allv.to_excel(xl, sheet_name="All videos", index=False)
        style(xl.sheets["All videos"], allv)
        for k, df in frames.items():
            name = LABELS.get(k, k)[:31]
            df.to_excel(xl, sheet_name=name, index=False)
            style(xl.sheets[name], df)
        summary.to_excel(xl, sheet_name="Summary", index=False)
        tracks.to_excel(xl, sheet_name="Summary", index=False, startrow=len(summary) + 2)
        style(xl.sheets["Summary"], summary)

    print(f"\nWrote {OUT.relative_to(ROOT)}")
    print(summary.to_string(index=False))
    print("\nBy track:\n" + tracks.to_string(index=False))
    print("\nTop 10:")
    print(allv.head(10)[["rank", "title", "channel", "sources"]].to_string(index=False))


if __name__ == "__main__":
    main()
