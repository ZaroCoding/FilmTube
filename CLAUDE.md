# FilmTube

## Goal

FilmTube is a website listing **exactly 1000 must-watch YouTube videos** on
**filmmaking, photography, cinematography and editing**, built for the
filmmaking society at IIT Kharagpur.

It is inspired by Karpathy's HackerTube, which ranks YouTube videos recommended
in Hacker News comments by the **number of distinct months** in which they were
recommended. A video that keeps getting recommended year after year beats one
that went viral in a single thread.

The owner does not write code. Claude writes and runs everything, and explains
results in plain language.

## Source

**Reddit posts and comments only**, via the Arctic Shift API. Each post/comment
linking a YouTube video counts as one recommendation, dated by its timestamp.
Subreddits: r/Filmmakers, r/cinematography, r/editors, r/photography,
r/videography, r/AskPhotography, r/postproduction, r/VideoEditing,
r/colorists, r/Screenwriting.

(The owner's YouTube playlist and a society Google Form were considered and
dropped.)

## Folder layout

```
FilmTube/
├── CLAUDE.md          this file
├── PLAN.md            the owner's stage-by-stage build plan and its status
├── README.md          short human-facing overview
├── requirements.txt   Python dependencies
├── .env.example       names of required secrets (no real values)
├── .env               real secrets (never committed)
├── data/
│   ├── raw/           untouched downloads: Reddit JSON
│   └── processed/     cleaned, merged, scored tables produced by scripts
├── scripts/           Python pipeline scripts, numbered by phase
└── site/              the website (Astro + Tailwind, static output)
```

`data/raw/` is not committed: it is very large (many GB) and holds
Reddit usernames. Everything in it must be re-creatable by running the
collection scripts.

## Pipeline phases

**[PLAN.md](PLAN.md) is the owner's build plan (stages 0-8) and is
authoritative.** Run its stages one at a time, in order; after each, show
results and wait for the owner's go-ahead. Keep each stage's status in PLAN.md
current. The phases below summarise the data side of it.

Scripts in `scripts/` are numbered in run order, e.g. `01_fetch_reddit.py`.

1. **Collect** → `data/raw/`
   - Reddit (`01_fetch_reddit.py`): page through every post and comment of each
     subreddit, keep only those containing youtube.com / youtu.be, save to
     `data/raw/reddit/<sub>_<posts|comments>.jsonl`. Resumable (state in
     `data/raw/reddit/state/`). Arctic Shift's text search times out on busy
     subreddits, so filtering happens locally. Used for r/colorists and
     r/postproduction.
   - Big subreddits (`03_import_reddit_downloads.py`): the owner downloads
     `r_<sub>_<posts|comments>.jsonl` from the Arctic Shift download tool into
     `data/raw/`. The script reports which files are finished / still
     downloading (`.crswap` present) / stuck, streams finished ones line by
     line, and writes YouTube-linking rows to `data/raw/reddit/` in the same
     format. Re-running skips files already imported.
2. **Extract and classify** → `data/processed/mentions.csv` (PLAN stage 2)
   - Pull YouTube video IDs out of every link format (`watch?v=`, `youtu.be/`,
     `shorts/`, `embed/`, `live/`). Drop playlist/channel links that don't
     point to a single video.
   - Drop deleted authors, bots, mentions under 60 characters of own text, and
     self-promotion. Label each mention with Sonnet (strong_recommendation,
     recommendation, neutral, joke, criticism, self_promo). Cache labels.
3. **Score and enrich** → `data/processed/candidates.csv` (PLAN stage 3)
   - Score with the owner's formula (PLAN section 3d; until supplied: distinct
     calendar months with a recommendation, then distinct recommenders, then
     total mentions). Gate: at least 2 distinct recommending authors.
   - Look up videos with the YouTube Data API (cached). Remove private,
     deleted, non-embeddable, Shorts, non-English and off-topic videos.
   - Sonnet adds track, level, why-watch and tags to the top 3,000; the top
     1,300 become candidates.
4. **Curate** → `site/src/data/videos.json` (PLAN stage 4)
   - The owner's society reviews a sheet of candidates; a script turns the
     finished sheet into exactly 1000 videos, checking per-track quotas. If
     fewer are kept, report the shortfall instead of padding with weak picks.
5. **Design, build, critique, deploy** → `site/` (PLAN stages 5-8)

## Rules

- **Python for all data work.** Scripts live in `scripts/`, run inside the
  project venv (`.venv`), and dependencies go in `requirements.txt`.
- **Never commit `.env`** or any file holding API keys or tokens. Secrets go in
  `.env`; their names (without values) go in `.env.example`.
- **Always show the owner sample output.** After running any script, print and
  show a few example rows (and row counts) of what it produced, so the owner can
  sanity-check results without reading code.
- Scripts must be re-runnable: same inputs, same outputs; never edit
  `data/raw/` by hand.
- Explain decisions and results in plain, non-technical language.

## Running things

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python scripts\01_fetch_reddit.py
```
