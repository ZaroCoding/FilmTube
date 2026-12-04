# FilmTube build plan

The owner's step-by-step plan, adapted to decisions made since it was written.
Claude runs the stages **one at a time, in order**, and stops after each one to
show results and wait for the owner's go-ahead before starting the next.
Stages marked *Plan mode* start with a written plan the owner approves first.

## Decisions that override the original prompts

- **1000 videos, not 500.** Intermediate counts are scaled to match
  (original 1,500 → 3,000 to label; 650 → 1,300 candidates).
- **Reddit is the only source.** The YouTube playlist and the society Google
  Form were dropped (2026-12-04). Ignore every mention of them below.
- **Big subreddits come from the Arctic Shift download tool**, not the API
  (`03_import_reddit_downloads.py`). A Hugging Face copy of Arctic Shift
  (open-index/arctic) is the fallback if a download gets stuck.
- **Sonnet means `claude-sonnet-5-5`** (latest Sonnet).

## Still needed from the owner

Original placeholders that were never filled in. Each must arrive before its
stage starts:

| Needed | What it is | Needed by |
|---|---|---|
| Section 3d | Scoring formula | Stage 3 (until then: distinct months, then distinct recommenders, then total mentions) |
| Section 3e | List of tracks (e.g. Cinematography, Editing, ...) | Stage 3 |
| Section 7 | Design brief | Stage 5 |
| `YOUTUBE_API_KEY` in `.env` | Video metadata lookups | Stage 3 |
| How classification runs | `ANTHROPIC_API_KEY` in `.env` (Batch API, cheapest at this size) or Claude Code subagents | Stage 2 |

---

## Stage 0 — Project brain ✅ done

CLAUDE.md (goal, folder layout, pipeline, rules), Python venv, git repo.

## Stage 1 — Collect ⏳ in progress

Get every post and comment containing youtube.com / youtu.be from: r/Filmmakers,
r/cinematography, r/editors, r/photography, r/videography, r/AskPhotography,
r/postproduction, r/VideoEditing, r/colorists, r/Screenwriting.

- Done: r/colorists and r/postproduction via the API (`01_fetch_reddit.py`).
- Done: posts and comments of r/VideoEditing; posts of r/Screenwriting and
  r/AskPhotography.
- Waiting on downloads: the rest. When every download is finished, run
  `03_import_reddit_downloads.py` and report **rows per subreddit** (posts and
  comments).

## Stage 2 — Extract and classify (*Plan mode*)

- Extract every YouTube video ID from `data/raw/` into one mentions table:
  video_id, comment text, author, subreddit, date, upvotes, thread title,
  permalink.
- Drop deleted authors, bots, comments under 60 characters of their own text
  (excluding the link), and self-promotion.
- Classify each mention with Sonnet, using the thread title as context:
  `strong_recommendation`, `recommendation`, `neutral`, `joke`, `criticism`,
  `self_promo`. Run in parallel batches; cache results so reruns cost nothing.
- **First run on 200 mentions and show 20 random results** so the owner can
  judge accuracy before the full run.

## Stage 3 — Score and enrich

- Score videos with the formula from section 3d (still needed). Gate: at least
  **2 distinct recommending authors**.
- Fetch metadata with YouTube `videos.list` in batches of 50 (cached).
- Remove private, deleted, non-embeddable, Shorts and non-English videos.
- Use Sonnet on the **top 3,000** to add: track (from section 3e), level,
  a one-line why-watch in plain English, and 3-5 tags.
- Merge duplicates (re-uploads of the same video).
- Export the **top 1,300** to `candidates.csv` and show the top 10 per track.

## Stage 4 — Curation sheet

- Turn `candidates.csv` into a Google Sheets-ready file with columns:
  keep (Y/N), track, level, order_in_track, reviewer_note, plus title,
  channel, duration, link, score, why_watch.
- Write a script that reads the finished sheet back (as CSV) and builds
  `site/src/data/videos.json` with **exactly 1000 videos**, checking the
  quotas per track and failing loudly if anything is missing.

## Stage 5 — Design directions (before building)

- Use the frontend-design skill and the design brief (section 7, still needed).
- Make 3 genuinely different visual directions as static HTML mockups of the
  home page and a track page, each with its own fonts, colours and layout idea.
  No generic SaaS look, no purple gradients, no default Inter-on-white.
- Screenshot each and explain the idea behind it.
- The owner picks one with the society; then lock it as design tokens in
  `site/design-tokens/` and document them in CLAUDE.md.

## Stage 6 — Build the site (*Plan mode*)

- Astro + Tailwind in `site/`, static output, using the locked tokens.
- Pages: Home (hero, Start Here row, tracks grid, recently added); Track page
  (ordered learning path with progress); Video page (lite YouTube embed,
  why-watch, the Reddit quotes that recommended it with links, next/previous
  in path); Search (instant, fuzzy, filter by track/level/length); Watch later;
  My progress; About/credits.
- Progress and watch-later in localStorage, no accounts.
- Keyboard shortcuts: `/` search, `j`/`k` next/previous, `w` watch later.
- Screenshot every page at 390px and 1440px wide (Playwright) and fix anything
  that looks off before showing the owner.

## Stage 7 — Critique loop (run 2-3 times)

- Review as a senior product designer: screenshot every page on mobile and
  desktop, list the 15 biggest problems (hierarchy, spacing, typography,
  contrast, motion, empty states), ranked. Fix the top 10 and show
  before/after screenshots.
- Then run Lighthouse and an accessibility audit; get performance,
  accessibility and best practices above 90.

## Stage 8 — Deploy

- Create a GitHub repo, push, and walk the owner click-by-click through
  deploying to Cloudflare Pages (or Vercel) with auto-deploy on push.
- Add Open Graph images for each track, a sitemap, a favicon and a 404 page.
