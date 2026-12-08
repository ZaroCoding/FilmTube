# FilmTube: plan for building the real site (Stage 6)

Written 2026-12-07, updated with your new features; open sign-up replaced invite-only on
2026-12-08. Nothing in it has been built. The points table was approved on 2026-12-08.

**Status (2026-12-07):**
- Step 1 (Gemini descriptions): done. The owner approved removing 161 weak
  videos, leaving 822 (815 with a Gemini or Claude description). The 168
  suggested removals are in `data/processed/suggested_drops.csv` (Claude would
  remove 161) with the reason for each.
- Step 2 (site without accounts): built.
- Step 3 (online): done. On GitHub (ZaroCoding/FilmTube, public on
  2026-12-07) and published by Cloudflare Workers (not Pages), settings in
  `site/wrangler.jsonc`; every upload to `main` goes live by itself.
- Step 5: own lists work on the device; syncing waits for sign-in.
- Steps 4, 6, 7: database rules written in `database/schema.sql` and tested
  locally (`npm --prefix database test`). Still to do once the Supabase project
  exists: run the SQL, connect sign-in, build the member screens, write the
  server function that checks suggested links, and repeat the safety tests live.

**Sign-in (2026-12-08):** Supabase project created, rules and 822 videos loaded,
Google sign-in published. Profile page built (`site/src/pages/profile.astro`) and
put online the same day, after the owner tested it. Saved videos sync to the account (`site/src/lib/sync.js`);
`database/002_account_sync.sql` has been run on the live database.
The two `PUBLIC_SUPABASE_*` values are Cloudflare build variables.

## Community rules decided 2026-12-08 (watch counting, notes and comments live; suggesting and voting live; leaderboard and moderator page live; house rules, phone fixes, keep-awake job and backup script published; Cloudflare secrets for the job still to be added)

These replace anything below or in `database/schema.sql` that differs.

- **Earn your vote:** voting to add or hide needs 7 days since joining and 5
  videos watched (80% actually played on FilmTube). Moderators vote at once.
  Anyone may suggest from day one.
- **3 votes add** a video (not counting the suggester); **5 requests hide** one.
- **Points** table below approved, with a cap: only 3 added videos per member
  per month earn points.
- **Moderators:** the owner and two others; the owner adds them in Supabase.
- **Reports:** a note or comment is hidden at 3 reports from members who have
  earned their vote, until a moderator reviews it. Anyone may report.
- **Members' own videos:** later, after launch.

## What you get

The mockup (`site/mockups/final.html`), made real: members sign in, and what
they do is saved and seen by others.

| Page | What's on it |
|---|---|
| Home | 3x3 grid, more on scroll, search, filters, "Surprise me" |
| Lists | One numbered wall per topic (no video length), plus members' lists |
| Video | Player, like, dislike, watched, watch later, add to list, ask to remove, why it's here, notes, comments, up next |
| Vote | Paste a link, vote on suggestions |
| New (side menu) | Videos members have added, newest first. Until there are some, the newest videos on the list |
| Leaderboard (side menu) | Members ranked by points, all time and this month |
| Liked, Watch later, History | Your own videos |
| Profile | Full name, batch nickname, passing year |
| Moderators | Reported comments, hidden videos, restore |
| About | Where the videos came from, house rules, what we store |

## The rules

Confirmed by you (2026-12-07):
- A suggested video is added when **3 members other than the suggester** vote yes (changed 2026-12-08).
- A video is **hidden when 5 members** ask to remove it. Moderators can restore it.
- **Open sign-up** (owner, 2026-12-08, replaces invite only): anyone with the
  link signs in with any Google account and registers with name, nickname and
  passing year. Moderators can block a person. All member data is in Supabase.
- Comments and notes have a **report** button; moderators can hide them.
- Notes are short "watch this because..." lines; comments are general talk.

My choices for details we haven't discussed. Change any of them:
- **Members only** (owner, 2026-12-08): videos need sign-in and registration;
  About and Privacy stay open. The lock is in the browser: the video links are
  public YouTube videos and are not treated as secret.
- Others see your nickname and passing year. Only moderators see your full name.
- Like counts are shown. Dislike counts are visible to moderators only.
- A suggestion needs a link **and a topic** (one tap), so it lands in the right
  list. "What does it teach?" stays optional. The title is filled in for you.
- Members can edit or delete their own notes, comments and lists.

## Points and leaderboard (approved 2026-12-08)

| What you do | Points |
|---|---|
| Watch a video (at least 80% actually played) | 1 if under 20 minutes, 2 if 20-60, 3 if over an hour |
| Your suggestion gets its 3 votes | 10 |
| The same, in a thin topic (under 50 videos: producing, sound, lighting, post-production) | 20 |
| Your video is later removed by vote | its points are taken back |
| Comment or note on a video (30 characters or more) | 2, once per video |
| Likes and votes | 0 |

Likes earn no points (owner, 2026-12-07). A comment hidden by a moderator loses
its points. Each video counts once per person. Ticking "watched" by hand earns nothing; the
player on the site has to play it.

## What it runs on (all free plans)

| Service | Job | Catch |
|---|---|---|
| GitHub | Keeps a copy of the project online | None for us. Private is fine |
| Supabase | Sign-in and the database | A free project is **paused after a quiet week**. I'll add a small daily automatic check to keep it awake |
| Cloudflare Pages | Puts the website online | Limit of 20,000 files; we need far fewer |
| Google sign-in | Proves who members are | Needs a one-time setup in Google's console |
| Gemini (step 1 only) | Writes the missing descriptions | Free daily limits; one key is enough |

Expected cost: nothing. A custom web address (like filmtube.in) is optional and
paid; without it the address ends in `.pages.dev`.

## Build order

I stop after each step and show you the result.

| Step | What I do | What you do | You can then |
|---|---|---|---|
| 1. Finish the video data | Gemini writes the 680 missing descriptions and levels and re-checks the 14 doubtful videos. First a 20-video test against ones Opus already wrote | Put one free Gemini key in `.env` | Read samples and any videos they'd drop |
| 2. Build the site without accounts | Turn the mockup into the real pages | Nothing | Browse and watch all videos on your computer |
| 3. Put a private copy online | Save to GitHub, publish a test address | Create GitHub and Cloudflare accounts (I guide each click) | Open it on your phone |
| 4. Sign-in | Database, Google sign-in, registration form | Create the Supabase project and Google sign-in setup; **test with your account** | Sign in |
| 5. Personal features | Like, dislike, watched, watch later, history, own lists | Nothing | Keep your own lists across devices |
| 6. Community features | Notes, comments, report, suggest, vote, remove, New page, points, leaderboard, moderator page with blocking | Name 2 or more moderators | Try voting with a few members |
| 7. Safety testing | Check nobody can vote twice, read full names, or change another member's things | Ask 5 or 6 members to try it | Trust it |
| 8. Polish and launch | Design critique, phone checks, speed and accessibility (PLAN stages 7-8) | Share the link | Launch |

Step 1 now uses little of your Claude allowance: Claude writes the script and
checks samples, Gemini does the writing.

## Risks to settle early

- **Strangers and fake accounts:** with open sign-up, one person with five
  Google accounts could add or hide a video, or farm points. Moderators can
  block accounts and restore videos; the vote number can be raised.
- **Five votes needs five active members.** With a small group, suggestions will
  wait. The number is a setting we can lower.
- **Privacy:** we store names and email addresses. The About page will say so,
  and anyone can ask to be deleted.
- **Backups:** I'll add a script that saves a copy of members' data to your
  computer. That copy is never committed to GitHub.

## Technical notes (for Claude)

- Astro + Tailwind, static output in `site/`. Design tokens from the mockup in
  `site/design-tokens/`, documented in CLAUDE.md.
- A static page per launch video; one client-rendered watch page for videos
  added by members. Hidden and added videos are read from the database.
- Supabase tables: profiles, moderators, reactions, saves, notes_comments,
  reports, lists, list_items, suggestions, suggestion_votes, removal_requests,
  added_videos, hidden_videos, blocked, watch_events (points are computed in the
  database, never sent by the browser).
- Every rule is enforced in the database (row level security, unique keys,
  triggers), never only in the browser. New tables need explicit grants.
- A member is a signed-in account with a profile row and no `blocked` row. The
  number of votes is one setting (default 5).
- Watch points use played seconds from the YouTube iframe API, not position.
- Step 1: `GEMINI_API_KEY` in `.env`, about 20 videos per request, public video
  details only, cached and resumable.
- Suggested links are checked server-side with YouTube oEmbed (exists, public,
  embeddable, not already listed). No API key. It does not give length or
  language, so voters judge those.
- Keys go in `.env`; names in `.env.example`. Only the public Supabase key
  reaches the browser.
