# FilmTube

## Goal

FilmTube is a website listing **exactly 500 must-watch YouTube videos** on
**filmmaking, photography, cinematography and editing**, built for the
filmmaking society at IIT Kharagpur.

It is inspired by Karpathy's HackerTube, which ranks YouTube videos recommended
in Hacker News comments by the **number of distinct months** in which they were
recommended. A video that keeps getting recommended year after year beats one
that went viral in a single thread.

The owner does not write code. Claude writes and runs everything, and explains
results in plain language.

## Sources

1. **Reddit posts and comments** via the Arctic Shift API. Each post/comment
   linking a YouTube video counts as one recommendation, dated by its timestamp.
   Subreddits: r/Filmmakers, r/cinematography, r/editors, r/photography,
   r/videography, r/AskPhotography, r/postproduction, r/VideoEditing,
   r/colorists, r/Screenwriting.
2. **Owner's YouTube playlist**: hand-picked videos, fetched with the YouTube
   Data API.
3. **Society Google Form**: member recommendations, exported as CSV from the
   form's response sheet.

## Folder layout

```
FilmTube/
├── CLAUDE.md          this file
├── README.md          short human-facing overview
├── requirements.txt   Python dependencies
├── .env.example       names of required secrets (no real values)
├── .env               real secrets (never committed)
├── data/
│   ├── raw/           untouched downloads: Reddit JSON, playlist JSON, form CSV
│   └── processed/     cleaned, merged, scored tables produced by scripts
├── scripts/           Python pipeline scripts, numbered by phase
└── site/              the static website (HTML/CSS/JS) built from processed data
```

`data/raw/` is not committed: it can be large and the form export contains
members' personal details. Everything in it must be re-creatable by running the
collection scripts.

## Pipeline phases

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
   - Playlist (`02_fetch_playlist.py`): fetch all items from the owner's
     playlist via YouTube Data API into `data/raw/playlist.jsonl`.
   - Form: place the exported CSV at `data/raw/form_responses.csv`.
2. **Extract** → `data/processed/mentions.csv`
   - Pull YouTube video IDs out of every link format (`watch?v=`, `youtu.be/`,
     `shorts/`, `embed/`, `live/`), one row per (video, source, author, date).
   - Drop playlist/channel links that don't point to a single video.
3. **Enrich** → `data/processed/videos.csv`
   - Look up each unique video ID with the YouTube Data API: title, channel,
     duration, view count, publish date, availability. Cache responses so the
     API quota isn't spent twice.
4. **Filter**
   - Remove deleted/private videos, music videos, trailers and off-topic
     content. Keep only filmmaking, photography, cinematography and editing.
5. **Score** → `data/processed/scored.csv`
   - Primary score: number of **distinct calendar months** with at least one
     recommendation (HackerTube style). Tie-breakers: distinct recommenders,
     then total mentions.
   - How the playlist and form are weighted against Reddit is an open decision
     for the owner (e.g. bonus months, or guaranteed inclusion). Record the
     chosen rule here once decided.
6. **Select** → `data/processed/top500.csv`
   - Take exactly 500 videos. If filtering leaves fewer, report the shortfall
     instead of padding with weak picks.
7. **Build site** → `site/`
   - Generate a static site from `top500.csv`: rank, thumbnail, title, channel,
     score, category, and links to the original recommendations.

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
