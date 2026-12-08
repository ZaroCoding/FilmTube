# FilmTube build plan

The owner's step-by-step plan, adapted to decisions made since it was written.
Claude runs the stages **one at a time, in order**, and stops after each one to
show results and wait for the owner's go-ahead before starting the next.
Stages marked *Plan mode* start with a written plan the owner approves first.

## Current decisions (override anything older)

- **Removed 161 weak videos: 822 at launch** (owner, 2026-12-07), listed in
  `data/processed/suggested_drops.csv`.
- **Build with the 983 videos we have** (owner, 2026-12-07). Replaces the
  "at least 1000" launch target below; the per-channel cap stays at 8.
- **At least 1000 videos on the site at launch, Reddit and other sources
  together** (owner, 2026-12-06, later the same day; replaces "500 = 200
  Reddit + 300 other"). No fixed split between sources: every video that
  passes the rules is kept, not trimmed to a quota. If fewer than 1000 pass,
  report the shortfall and propose how to close it rather than lowering the
  bar silently. Members can add more after launch through the site.
- **Labelling runs on Claude Haiku 5.5 subagents** inside Claude Code (owner
  has no API budget), many in parallel; Claude reviews their output.
- **Every video must take the viewer deeper; nothing shallow** (owner,
  2026-12-06, widened). Two kinds qualify: (1) **craft lessons**: a concrete
  skill or technique in filmmaking, photography, cinematography, editing,
  colour, sound, VFX or screenwriting (many of the list); (2) **understanding
  and taste**: videos that build a deeper sense of the art, e.g. why a film
  works or fails, what great directors do differently, pacing as rhythm and
  feeling rather than clip length, video essays on the beauty of a film's
  editing or cinematography, how a photographer sees. Out: anything shallow:
  gear unboxings, vlogs, showreels, trailers, music videos, self-promotion,
  listicles, reaction or trivia videos that don't explain anything.
- **Model split** (owner, 2026-12-06): **Opus 5.5** subagents do the thinking
  (judging depth and relevance, track, level, why-watch); **Haiku 5.5**
  subagents do the repetitive work (labelling mentions, sorting, sifting).
  Claude reviews both.
- **Reddit data: use what we have now.** 75,739 YouTube-linking rows across
  10 files (see Stage 1). Stuck downloads are optional extras: import them if
  they finish, but don't wait for them.
- **No society review before publishing** (2026-12-06). The 500 are chosen by
  the criteria in this plan; the owner may glance over the final list. The
  society's role is suggesting more videos through the site after launch.
- **Stage 3B runs first, now** (owner's request, 2026-12-06): five agents
  gather the other-source videos in parallel; results go into an Excel sheet.
- **The site gets member accounts** (Stage 6): name, batch nickname and passing
  year; signed-in members can recommend more videos.
- The YouTube playlist and the society Google Form were dropped (2026-12-04).
- The Hugging Face copy of Arctic Shift (open-index/arctic) was tested on
  2026-12-06 and **rejected**: each monthly file mixes every subreddit
  unsorted, so pulling ours means downloading ~1.5 TB, and its comments stop
  at July 2022.
- **Sonnet means `claude-sonnet-5-5`** (latest Sonnet).

## Still needed from the owner

| Needed | What it is | Needed by |
|---|---|---|
| Section 3d | Scoring formula | Stage 3 (until then: distinct months, then distinct recommenders, then total mentions) |
| Section 3e | List of tracks (e.g. Cinematography, Editing, ...) | Stage 3 |
| Section 7 | Design brief | Stage 5 |
| `YOUTUBE_API_KEY` in `.env` | Video metadata, channel uploads, Stage 3B | Stage 3 |
| How classification runs | `ANTHROPIC_API_KEY` in `.env` (Batch API, cheapest at this size) or Claude Code subagents | Stage 2 |
| Which other sources to use | Outcome of the Stage 3B brainstorm | Stage 3B |
| Sign-in method and moderators | See Stage 6 | Stage 6 |

---

## Stage 0 — Project brain ✅ done

CLAUDE.md (goal, folder layout, pipeline, rules), Python venv, git repo.

## Stage 1 — Collect Reddit ✅ done (with the data we have)

Rows with YouTube links, from `data/raw/reddit/`:

| Subreddit | Posts | Comments |
|---|---|---|
| r/VideoEditing | 24,025 | 16,510 |
| r/videography | 20,633 (from 2020 only) | — |
| r/Screenwriting | 6,297 | — |
| r/editors | 4,219 | — |
| r/colorists | 992 | 1,688 |
| r/AskPhotography | 1,262 | — |
| r/postproduction | 101 | 12 |

Missing: r/Filmmakers, r/cinematography and r/photography entirely, plus the
comments of r/editors, r/videography, r/Screenwriting and r/AskPhotography.
These downloads stalled on 2026-12-04. If the owner restarts and finishes any of
them, run `03_import_reddit_downloads.py` and redo Stages 2-3A; until then,
Reddit picks lean towards editing and screenwriting.

## Stage 2 — Extract and classify (*Plan mode*) ✅ done

**Result 2026-12-06:** all 5,094 mentions labelled (25 Haiku subagents, ~3
minutes; 8 they skipped were labelled by Claude). `labels.csv`: neutral
2,118, recommendation 2,010, self_promo 536, strong 270, joke 88, criticism
81. **567 videos have 2+ distinct people recommending them** (median 2
distinct months, max 51); 41 of these are also in the other-source list.
These 567 go into Stage 3A.

**Plan (approved 2026-12-06; owner has no API budget):**
1. `scripts/02_extract_mentions.py` (free, local): pull every video ID from
   `data/raw/reddit/*.jsonl` into `data/processed/mentions_all.csv`, with
   thread titles filled in where we have the thread's post. Apply the drops
   below and record why each row was dropped.
2. **Only label what can matter:** a video needs 2+ distinct recommenders to
   qualify, so mentions of videos linked by only one (kept) author are never
   labelled. This shrinks the labelling job several-fold.
3. Labelling runs on **Claude Haiku 5.5 subagents inside Claude Code** (the
   owner's plan, no API cost), many in parallel, each taking one batch file
   from `data/processed/label_batches/` and writing its answers to
   `data/processed/label_results/`. A merge step caches all labels in
   `data/processed/labels.csv`, so reruns only label new mentions.
4. **Test first:** 200 random mentions, then show the owner 20 at random.
   The full run starts only after the owner says the labels look right.

Status 2026-12-06: extraction done (`02_extract_mentions.py`): 77,824
YouTube links -> 53,253 kept mentions (18,384 under 60 chars, 5,738 deleted
authors, 449 bots dropped). 1,665 videos have 2+ distinct authors, so only
**5,094 mentions need a label**. Test run done: 199 of 200 labelled by 4
Haiku subagents in ~40 seconds (`02b_merge_labels.py` merges them into
`labels.csv`): 80 recommendation, 73 neutral, 24 self_promo, 17 strong, 4
joke, 1 criticism. **Waiting for the owner's go-ahead on the full run.**

- Extract every YouTube video ID from `data/raw/reddit/` into one mentions
  table: video_id, comment text, author, subreddit, date, upvotes, thread
  title, permalink.
- Drop deleted authors, bots, comments under 60 characters of their own text
  (excluding the link), and self-promotion (r/videography posts are full of
  "my first music video" posts).
- Classify each mention with Sonnet, using the thread title as context:
  `strong_recommendation`, `recommendation`, `neutral`, `joke`, `criticism`,
  `self_promo`. Run in parallel batches; cache results so reruns cost nothing.
- **First run on 200 mentions and show 20 random results** so the owner can
  judge accuracy before the full run.

## Stage 3A — Score, enrich and check the Reddit videos ✅ done (2026-12-07)

Result (`scripts/07_reddit_candidates.py`): 567 videos with 2+ recommending
people -> 473 pass yt-dlp checks (43 deleted/private, 43 under 3 min, 5 not
English, 3 not embeddable) -> 12 Opus 5.5 judges
(`scripts/judge_depth_instructions.md`) approved 183 -> Claude overruled 11
(gear, one-effect recipes, version-specific fixes, a duplicate) -> **172 in
`data/processed/candidates_reddit.csv`** (129 craft lessons, 43
understanding; each with track, level, why-watch, tags). Heavy on colour (72;
Cullen Kelly 22) because the colour/editing subreddits are the ones we have.

**Combined: 172 Reddit + 736 other - 27 overlap = 881 distinct videos, 119
short of 1000.** Options in the 2026-12-07 status report.

**Gap-closing run (2026-12-07, owner approved options 1 and 2):**
- Option 1, film-understanding channels (`scripts/04f_channels_understanding.py`,
  24 channels, 5 handles failed): 229 judged by Opus, 116 approved after
  review, **88 kept** (8-per-channel cap) -> `sources/channels_understanding.csv`.
- Option 2, re-judging earlier rejects (`scripts/08_rejudge_pool.py`): 484
  channel/Stack Exchange rejects + 372 Haiku-flagged HN rejects judged by
  Opus; 113 approved after review; **46 kept**, 67 blocked by the 8-per-channel
  cap -> `sources/rejudged.csv`.
- **New total: 172 Reddit + 840 other - 29 overlap = 983 distinct videos,
  17 short of 1000.** Easiest close: raise the per-channel cap from 8 to 12
  (~67 already-approved videos waiting). Not yet done: owner's call.
- Loose ends: 2 option-1 videos still need a verdict (fetch retries); new
  Reddit downloads for r/Filmmakers, r/cinematography, r/photography are in
  `data/raw/` but may be partial (dated 2026-12-04/05), not yet imported.

The original stage text, for reference:

- Score videos with the formula from section 3d. Gate: at least **2 distinct
  recommending authors**.
- Fetch metadata with YouTube `videos.list` in batches of 50 (cached).
- Remove private, deleted, non-embeddable, Shorts and non-English videos.
- **"Does it teach?" check:** for the top ~600, fetch the transcript and have
  Sonnet judge whether it teaches something concrete (yes/no plus one-line
  reason), and add track (section 3e), level, a one-line why-watch in plain
  English and 3-5 tags.
- Merge duplicates (re-uploads of the same video).
- Export the **top 300** that pass to `data/processed/candidates_reddit.csv`
  (headroom to pick the best 200) and show the top 10 per track.

## Stage 3B — Other sources for the 300 ✅ done (awaiting owner's look)

Status 2026-12-06: all 5 sources done.
- **Hacker News:** 5,801 videos found -> 2,265 pass the bar -> 1,642 pass
  the checks -> 112 teach the craft. Haiku subagents gave a first verdict
  (`scripts/04e_judge_instructions.md`); Claude reviewed every "yes" and
  overruled 42 (science curiosities, programming, research demos, news,
  trivia, a duplicate). Verdicts: `scripts/04e_hackernews_judgments.json`.
- **Merged:** `data/processed/other_sources.xlsx` has 736 distinct videos
  (film channels 181, edit/colour/photo channels 221, curated lists 116,
  Stack Exchange 127, Hacker News 112); 19 found by 2+ sources.
- **All 736 kept** (owner, 2026-12-06: no cut; `TARGET = None` in
  `scripts/06_shortlist_other.py`), ranked in the "Shortlist" sheet and
  `data/processed/candidates_other.csv`. The earlier 400-video cut is
  described below for reference.
- **Earlier shortlist (superseded):** 400 videos. Score =
  independent sources (the two channel lists count as one, so Thomas Flight
  isn't double-counted) + strength within its own source. Max 6 per channel,
  max 100 per track. 14 shortlisted videos have 2+ independent sources.
  By track: photography 100, editing 56, cinematography 46, screenwriting 36,
  visual effects 30, colour 27, film analysis 25, post-production 20,
  lighting 20, directing 19, sound 16, producing 5. Left out: 226 below the
  cut-off, 94 by the channel cap, 16 by the photography cap.
- Track names are provisional until the owner supplies section 3e.

### Finishing brief (the prompt for the last step of 3B)

> **Goal:** close out Stage 3B with one clean shortlist of the ~400 strongest
> other-source candidates, from which Stage 4 picks the final 300.
>
> 1. **Finish Hacker News** (`scripts/04e_hackernews.py`). Reuse the caches
>    in `data/raw/hackernews/` (never re-download what is cached). Run the
>    bar (2+ months, or 2+ people, or a 50+ point story), then the yt-dlp
>    checks (available, not a Short, 3+ min, English, 6+ months old). Judge
>    every surviving video by hand on "does it teach the craft?", storing
>    verdicts in `scripts/04e_hackernews_judgments.json` (same format as
>    Stack Exchange's), with a track and a one-line reason. Write
>    `data/processed/sources/hackernews.csv`.
> 2. **Merge** with `scripts/05_merge_other_sources.py` into
>    `data/processed/other_sources.xlsx` (Excel must be closed first).
> 3. **Shortlist ~400** with `scripts/06_shortlist_other.py`: give every
>    video one comparable score built from its evidence. Independent sources
>    count most (Thomas Flight's double listing counts once), then each
>    source's own strength of evidence, then views relative to the channel.
>    Keep at most 6 per channel and a sensible spread across tracks. Write a
>    "Shortlist" sheet plus `data/processed/candidates_other.csv`, and show
>    counts per track and source, the top 15, and the cut-off line.
> 4. **Update this plan** with the numbers, and stop for the owner's go-ahead.

Five agents gather in parallel, one per source (source 1 is split in two).
Each writes a re-runnable script `scripts/04<letter>_<source>.py`, keeps its
downloads/caches in `data/raw/<source>/`, and writes every video that passes
to `data/processed/sources/<source>.csv`. Claude then merges these into
`data/processed/other_sources.xlsx` with clickable YouTube links.

### Rules every source shares

A video passes only if **all** of these hold:
- A single public YouTube video (not a playlist, channel or Short), still
  available, at least **3 minutes** long, spoken in English.
- **Teaches something concrete** about filmmaking, photography,
  cinematography, editing, colour, sound for film, directing or screenwriting,
  judged from title, description and (where available) transcript, with a
  one-line reason recorded. Out: gear unboxings and spec reviews, vlogs,
  showreels, trailers, music videos, short films shown without teaching,
  sponsored product promos, news, "top 10 cameras" lists.
- Published at least **6 months ago** (time to prove it isn't a fad).
- Passes its source's **"enough recommendations"** bar below.

### Per-source bars

| # | Source | Agent | "Enough recommendations" means |
|---|---|---|---|
| 1a | Educator channels: film, cinematography, directing, screenwriting, sound | A | Channel is an established teaching channel (mostly lessons, 50k+ subscribers or a recognised professional/institution). Video has at least **2x the channel's median views** and **20k+ views**; at most **8 videos per channel**. |
| 1b | Educator channels: editing, colour, photography | B | Same bar as 1a. |
| 2 | Stack Exchange (Photography, Video Production) | C | Linked in an **answer** that is **accepted or scored 5+**, or linked in **2+ different answers** by different people. |
| 3 | Expert-curated lists (film schools, guilds, festivals, software makers, respected editorial "best tutorials" lists) | D | Appears in **2+ independent lists**, or in **1 official educational playlist/course** from a recognised institution (ASC, BAFTA, Academy, Sundance, AFI, Blackmagic, Adobe, etc.) and has **10k+ views**. Lists of channels don't count; only lists naming individual videos. |
| 4 | Hacker News (stories and comments) | E | HackerTube-style: linked in **2+ distinct months** or by **2+ distinct people**, or one story with **50+ points**. |

Every output CSV has the same columns: `video_id, url, title, channel,
duration_min, views, published, source, evidence` (the numbers that made it
pass, e.g. "3 answers, top score 14"), `evidence_links` (where it was
recommended), `track_guess, teaches_reason`.

Not used: raw YouTube search results or view counts on their own (they reward
entertainment, not teaching). Later, society members add more through the
site (Stage 6).

## Stage 4 — Final selection (automatic, no society review) ✅ done (2026-12-07)

**Result** (`scripts/09_build_site_list.py`): **983 videos** in
`site/src/data/videos.json`, ordered by score within each track. Open points:
- 680 have no level, why-watch or tags yet (303 do).
- 14 are in the list from other sources although the Reddit depth judges
  turned them down.
- 45 have no recommendation link, 1 has no channel name.

The original stage text, for reference:

- Merge the Reddit candidates (Stage 3A) and the other-source sheet (3B),
  removing duplicates (a video found by several sources keeps all its
  evidence and ranks higher).
- Keep **every video that passes** (target: at least 1000 in total, no fixed
  Reddit/other split), ordered by score within each track; the owner may
  glance over the list.
- Build `site/src/data/videos.json`, checking the quotas and failing loudly
  if anything is missing or short.

## Stage 5 — Design directions (before building)

**Owner's direction, 2026-12-07 (replaces mockups A-C):** HackerTube's layout
and player mixed with Letterboxd's dark look and numbered lists.

Approved features:
- Home: 3x3 grid of 9 videos, more appear on scroll. Side menu. Videos play
  inside the site, with "up next" from the same list.
- Topic lists: numbered thumbnail wall with names, **no video length**.
- Watched / like / watch later on thumbnails, list progress, **dislike**.
- Search and filters, "why it's here" with recommendation links, "surprise me".
- **Ask to remove** a video.
- **Recommend by pasting a link; other members vote; 5 yes votes add it**
  (this replaces the moderator review queue in Stage 6).
- **Comments** and encouraging **notes** on videos, visible to others.
- **Members' own lists** (e.g. "Watch before your first film").
- Not approved: society photo banner.

**Design and these rules approved by the owner (2026-12-07):** the suggester's
own vote doesn't count; 5 members agreeing hides a video after a removal
request (moderators can restore); institute Google accounts only; report button
on comments, moderators can hide.

Mockup: `site/mockups/final.html`.


**Status 2026-12-07:** three mockups made (no brief; owner asked Claude to
propose) in `site/mockups/`: A Contact Sheet, B The Programme, C The
Timeline; screenshots in `site/mockups/shots/`. **Waiting for the owner's
pick** before locking design tokens.

- Use the frontend-design skill and the design brief (section 7, still needed).
- Make 3 genuinely different visual directions as static HTML mockups of the
  home page and a track page, each with its own fonts, colours and layout idea.
  No generic SaaS look, no purple gradients, no default Inter-on-white.
  Include the sign-in and "recommend a video" screens.
- Screenshot each and explain the idea behind it.
- The owner picks one; then lock it as design tokens in
  `site/design-tokens/` and document them in CLAUDE.md.

## Stage 6 — Build the site with member accounts (*Plan mode*)

**[BUILD_PLAN.md](BUILD_PLAN.md) is the current plan (written 2026-12-07,
awaiting approval) and replaces the text below where they differ.**

- Astro + Tailwind in `site/`. The 500 curated videos stay static pages (fast,
  free to host); accounts and member picks need a small hosted database with
  sign-in (e.g. Supabase, free tier). Pick the service in the plan.
- Pages: Home (hero, Start Here row, tracks grid, recently added, member
  picks); Track page (ordered learning path with progress); Video page (lite
  YouTube embed, why-watch, the Reddit or other-source recommendations with
  links, who recommended it, next/previous in path); Search (instant, fuzzy,
  filter by track/level/length/source); Watch later; My progress; Sign in /
  profile; Recommend a video; About/credits.
- **Accounts:** profile holds full name, batch nickname and passing year.
  Owner decisions for the plan:
  - *How people prove who they are.* Name + nickname + year alone can be
    typed by anyone, so impersonation is easy. Recommended: sign in with an
    email link or Google account (ideally restricted to institute email),
    then fill in the three profile fields.
  - *Who moderates.* Recommended: new recommendations go to a review queue;
    society moderators approve them before they appear, shown as
    "recommended by <nickname>, batch of <year>".
  - *What is public.* Recommended: nickname and passing year public, full
    name visible only to moderators.
- Recommend a video: paste a YouTube link, pick a track, write one line on
  what it teaches. The site checks the link is a real, public, embeddable
  video and not already listed.
- Progress and watch-later saved to the account when signed in; localStorage
  when not.
- Keyboard shortcuts: `/` search, `j`/`k` next/previous, `w` watch later.
- Screenshot every page at 390px and 1440px wide (Playwright) and fix anything
  that looks off before showing the owner.

## Stage 7 — Critique loop (run 2-3 times)

**Round 1 (2026-12-09):** every page checked at 390px and 1440px on a local copy
with made-up member data. Fixed: sign-in page now says what FilmTube is; Home
and New columns line up; ways out of empty screens; video buttons fit two rows
on phones; links underlined; headings in order; less page jumping. Lighthouse
(7 pages, phone and desktop): performance 91+, accessibility 100, best
practices 96+. Left: the video page still shifts a little while loading.
Account flows are not yet tested live.

- Review as a senior product designer: screenshot every page on mobile and
  desktop, list the 15 biggest problems (hierarchy, spacing, typography,
  contrast, motion, empty states), ranked. Fix the top 10 and show
  before/after screenshots.
- Then run Lighthouse and an accessibility audit; get performance,
  accessibility and best practices above 90.
- Test the account flows: sign up, edit profile, recommend a video, moderator
  approval, and that one member can't edit another's data.

## Stage 8 — Deploy

- Create a GitHub repo, push, and walk the owner click-by-click through
  deploying to Cloudflare Pages (or Vercel) with auto-deploy on push, plus
  setting up the database service and its secrets.
- Add Open Graph images for each track, a sitemap, a favicon and a 404 page.

## Stage 9 — Members' own videos (*Plan mode*) — planned, not built

Asked for by the owner on 2026-12-08: members can upload videos they made.
Needs sign-in (Stage 6) first. The details below are Claude's proposal and are
**not yet approved**.

### Open decision: where the video files live

| Option | How a member adds a video | Cost and catch |
|---|---|---|
| **A. Through YouTube (recommended)** | Uploads to their own YouTube (public or unlisted), pastes the link on FilmTube | Free. Needs a YouTube account. An unlisted video can be watched by anyone who has the link |
| B. Straight to FilmTube | Picks a file on their phone or computer | Video files are large and free storage fills quickly, so this likely means a paid service. Moderators become responsible for what we host |

Check current storage prices and limits before choosing B.

### Proposed rules (written for option A)

- A separate **"Members' work"** page. Member videos never mix into the topic
  lists, home grid, "Surprise me" or "up next" of the curated videos, which
  keep their "must teach something" bar (showreels and short films are out
  there).
- Adding one: link, title, kind (short film, edit, photo video, other), the
  member's role in it, an optional "what I'd like feedback on", and a tick
  that it is their own work or they made it with the team.
- Any length, including under 3 minutes.
- It appears at once, with no 5-vote wait, shown as "by <nickname>, batch of
  <year>".
- Other members can like and comment. The owner of the video can edit or
  remove it.
- Report button; moderators can hide it.
- Limit of 3 new videos per member per week.
- No leaderboard points for uploading or watching member work, so points can't
  be farmed.

### Build steps, when approved

1. Database rules and their tests (`database/`).
2. Link check on the server, shared with "recommend a video".
3. "Add my video" form, "Members' work" page, member video page.
4. Moderator controls and reports.
5. Safety tests: nobody can edit another member's video, outsiders can't see
   the page, hidden videos stay hidden. About page gets the house rules.

### Technical notes (for Claude)

- Prefer a separate `member_videos` table: `videos` drives points, the
  thin-topic count and the curated lists. Likes, comments and reports point at
  `videos` / `posts`, so they need extending to cover it.
- `ping_watch` treats any video as at least 180 s long; don't reuse it for
  member work.
- oEmbed confirms a video exists and can be embedded, not that the member made
  it; that rests on the tick box and reports.
