// Safety tests for schema.sql, run against a throwaway database on this computer.
//   npm --prefix database test
import { PGlite } from '@electric-sql/pglite';
import { readFileSync } from 'node:fs';

const db = new PGlite();
let passed = 0;
const failures = [];

// the small parts of Supabase that the schema relies on
await db.exec(`
  create role anon; create role authenticated; create role service_role;
  create schema auth;
  create table auth.users (id uuid primary key default gen_random_uuid(), email text not null);
  create function auth.uid() returns uuid language sql stable as
    $$ select nullif(current_setting('test.uid', true), '')::uuid $$;
  grant usage on schema auth, public to anon, authenticated, service_role;
  grant execute on function auth.uid() to anon, authenticated, service_role;
  -- stands in for the web request to YouTube: ids starting "gone" do not exist
  create schema extensions;
  create function extensions.http_get(address text) returns table (status int, content text) language sql as $$
    select case when address like '%3Dgone%' then 404 else 200 end,
           '{"title":"A title from YouTube","author_name":"A channel"}'::text $$;
`);
// UPGRADE_FROM=<old schema.sql> runs every check on "old database + one-off update" instead
const sql = (name) => readFileSync(new URL(name, import.meta.url), 'utf8');
if (process.env.UPGRADE_FROM) {
  await db.exec(readFileSync(process.env.UPGRADE_FROM, 'utf8'));
  await db.exec(sql('./003_community_rules.sql'));
  await db.exec(sql('./004_suggestions.sql'));
  await db.exec(sql('./005_keep_awake.sql'));
  await db.exec(sql('./006_blocked_members.sql'));
} else {
  await db.exec(sql('./schema.sql'));
}

const admin = async (sql, args) => { await db.exec('reset role'); return (await db.query(sql, args)).rows; };
const as = async (who, sql, args) => {
  await db.exec('reset role');
  await db.query(`select set_config('test.uid', $1, false)`, [who ?? '']);
  await db.exec(who ? 'set role authenticated' : 'set role anon');
  return (await db.query(sql, args));
};
const ok = (condition, name) => (condition ? passed++ : failures.push(name));
const refused = async (name, run) => {
  try {
    const result = await run();
    // row rules often hide rows instead of raising: nothing read or changed also counts
    ok(!result.rows.length && !result.affectedRows, name);
  } catch { passed++; }
};

// Supabase refuses an UPDATE or DELETE with no WHERE from the website, even inside our functions
const careless = (await db.query(`select proname, prosrc from pg_proc where pronamespace = 'public'::regnamespace`)).rows
  .filter((f) => f.prosrc.replace(/--.*$/gm, '').split(';').some((part) => {
    const change = part.search(/(^|[^a-z_])(delete\s+from\s+\w+|update\s+\w+\s+set)\b/i);
    return change >= 0 && !/\bwhere\b/i.test(part.slice(change));
  })).map((f) => f.proname);
const carelessNames = careless.join(', ');

const agreed = (await db.query('select * from settings')).rows[0];
const rules = [agreed.votes_to_add, agreed.votes_to_hide, agreed.reports_to_hide, agreed.vote_after_days, agreed.vote_after_watches, agreed.monthly_point_cap];
// most checks are about other things, so voting is open at once until "earning the vote" below
await db.exec('update settings set vote_after_days = 0, vote_after_watches = 0');

ok(!carelessNames, `every change inside a function names its rows (${carelessNames})`);

// ---------- people
const names = ['asha', 'bo', 'chi', 'dev', 'eli', 'fay', 'gus', 'mod'];
const id = {};
for (const n of names) {
  id[n] = (await admin('insert into auth.users (email) values ($1) returning id', [`${n}@x.test`]))[0].id;
  await as(id[n], 'insert into profiles (id, full_name, nickname, passing_year) values ($1, $2, $3, 2028)', [id[n], `Full ${n}`, n]);
}
await admin('insert into moderators values ($1)', [id.mod]);
await admin(`insert into videos (id, title, topic, duration_sec) values
  ('aaaaaaaaaaa', 'Short one', 'editing', 600), ('bbbbbbbbbbb', 'Long one', 'sound', 4000)`);

const newcomer = (await admin(`insert into auth.users (email) values ('new@x.test') returning id`))[0].id;
await refused('signed in but not registered: reads nothing', () => as(newcomer, 'select * from videos'));
await refused('signed in but not registered: cannot ask for removal', () => as(newcomer, `insert into removal_requests (video_id) values ('aaaaaaaaaaa')`));
await refused('cannot register in another name', () => as(id.bo, `insert into profiles (id, full_name, nickname, passing_year) values ($1, 'Fake', 'fake', 2028)`, [newcomer]));
await refused('signed-out visitors read nothing', () => as(null, 'select * from videos'));

// ---------- privacy
ok((await as(id.bo, 'select nickname from profiles')).rows.length === 8, 'members see nicknames');
await refused('members cannot read full names', () => as(id.bo, 'select full_name from profiles'));
await refused("members cannot fetch another's full name", () => as(id.bo, 'select * from profile_with_name($1)', [id.asha]));
ok((await as(id.mod, 'select * from profile_with_name($1)', [id.asha])).rows[0]?.full_name === 'Full asha', 'moderators see full names');
await refused('members cannot edit another profile', () => as(id.bo, `update profiles set nickname = 'zz' where id = $1`, [id.asha]));
await refused('members cannot make themselves moderator', () => as(id.bo, 'insert into moderators values ($1)', [id.bo]));
await refused('members cannot block people', () => as(id.bo, 'insert into blocked (user_id) values ($1)', [id.asha]));

// ---------- likes and lists
await as(id.asha, `insert into reactions (video_id, kind) values ('aaaaaaaaaaa', 'dislike')`);
ok((await as(id.bo, 'select * from reactions')).rows.length === 0, "likes and dislikes of others are private");
ok(Number((await as(id.bo, `select dislike_count('aaaaaaaaaaa') n`)).rows[0].n) === 0, 'members see no dislike count');
ok(Number((await as(id.mod, `select dislike_count('aaaaaaaaaaa') n`)).rows[0].n) === 1, 'moderators see the dislike count');
await refused('cannot react as someone else', () => as(id.bo, `insert into reactions (user_id, video_id, kind) values ($1, 'aaaaaaaaaaa', 'like')`, [id.asha]));
const list = (await as(id.asha, `insert into lists (name) values ('Before your first film') returning id`)).rows[0].id;
await refused("cannot add to another's list", () => as(id.bo, `insert into list_items (list_id, video_id) values ($1, 'aaaaaaaaaaa')`, [list]));
await refused("cannot delete another's list", () => as(id.bo, 'delete from lists where id = $1', [list]));

// ---------- saved to your account (the exact statements the browser sends, see site/src/lib/sync.js)
const saveLater = () => as(id.dev, `insert into saves (video_id, kind) values ('aaaaaaaaaaa', 'later') on conflict (user_id, video_id, kind) do nothing`);
await saveLater();
await saveLater();
ok((await as(id.dev, 'select * from saves')).rows.length === 1, 'saving the same video twice keeps one row');
await as(id.dev, `delete from reactions where video_id in ('aaaaaaaaaaa')`);
await as(id.dev, `insert into reactions (video_id, kind) values ('aaaaaaaaaaa', 'like')`);
await as(id.dev, `delete from reactions where video_id in ('aaaaaaaaaaa')`);
await as(id.dev, `insert into reactions (video_id, kind) values ('aaaaaaaaaaa', 'dislike')`);
const mine = (await as(id.dev, 'select video_id, kind, reacted_at from reactions where user_id = $1', [id.dev])).rows;
ok(mine.length === 1 && mine[0].kind === 'dislike' && mine[0].reacted_at, 'changing like to dislike leaves one dated reaction');
await refused('cannot backdate a reaction', () => as(id.dev, `update reactions set reacted_at = now() - interval '1 year'`));
const devList = (await as(id.dev, `insert into lists (name) values ('Lighting') returning id`)).rows[0].id;
const addItem = () => as(id.dev, `insert into list_items (list_id, video_id) values ($1, 'bbbbbbbbbbb') on conflict (list_id, video_id) do nothing`, [devList]);
await addItem();
await addItem();
ok((await as(id.dev, 'select l.id, i.video_id from lists l join list_items i on i.list_id = l.id where l.owner = $1', [id.dev])).rows.length === 1, 'own list keeps one copy of a video');
await as(id.dev, 'update lists set name = $2 where id = $1', [devList, 'Lighting basics']);

const visit = (who, video, at) => as(who, `insert into history (video_id, visited_at) values ($1, $2)
  on conflict (user_id, video_id) do update set video_id = excluded.video_id, visited_at = excluded.visited_at`, [video, at]);
await visit(id.dev, 'aaaaaaaaaaa', '2026-01-01T00:00:00Z');
await visit(id.dev, 'bbbbbbbbbbb', '2026-01-02T00:00:00Z');
await visit(id.dev, 'aaaaaaaaaaa', '2026-01-03T00:00:00Z');
const seenOrder = (await as(id.dev, 'select video_id from history order by visited_at desc')).rows.map((r) => r.video_id);
ok(seenOrder.join() === 'aaaaaaaaaaa,bbbbbbbbbbb', 'opening a video again moves it to the top of history');
ok((await as(id.eli, 'select * from history')).rows.length === 0, "others cannot read your history");
await refused('cannot add to another person\'s history', () => as(id.eli, `insert into history (user_id, video_id) values ($1, 'aaaaaaaaaaa')`, [id.dev]));
await refused("cannot change another person's history", () => as(id.eli, `update history set visited_at = now() where user_id = $1`, [id.dev]));
await refused("cannot delete another person's history", () => as(id.eli, `delete from history where user_id = $1`, [id.dev]));
await refused('cannot hand your history to someone else', () => as(id.dev, 'update history set user_id = $1', [id.eli]));
await refused('signed in but not registered: no history', () => as(newcomer, `insert into history (video_id) values ('aaaaaaaaaaa')`));
await refused('signed-out visitors have no history', () => as(null, 'select * from history'));
await refused('history only of real videos', () => visit(id.dev, 'zzzzzzzzzzz', '2026-01-04T00:00:00Z'));
await as(id.dev, `delete from history where video_id = 'bbbbbbbbbbb'`);
ok((await as(id.dev, 'select * from history')).rows.length === 1, 'you can delete your own history');

// ---------- comments
const long = 'This explains cutting on movement really well.';
const post = (await as(id.asha, `insert into posts (video_id, kind, body) values ('aaaaaaaaaaa', 'comment', $1) returning id`, [long])).rows[0].id;
await as(id.asha, `insert into posts (video_id, kind, body) values ('aaaaaaaaaaa', 'comment', $1)`, [long]);
await as(id.bo, `insert into posts (video_id, kind, body) values ('aaaaaaaaaaa', 'comment', 'nice')`);
await refused("cannot edit another's comment", () => as(id.bo, `update posts set body = 'changed' where id = $1`, [post]));
await refused('cannot unhide or hide a comment directly', () => as(id.asha, 'update posts set hidden = true where id = $1', [post]));
await refused('members cannot use the moderator hide', () => as(id.bo, 'select set_post_hidden($1, true)', [post]));
await refused('a note longer than 200 characters', () => as(id.bo, `insert into posts (video_id, kind, body) values ('aaaaaaaaaaa', 'note', $1)`, ['x'.repeat(201)]));
let board = (await as(id.bo, 'select * from leaderboard()')).rows;
ok(board.length === 1 && Number(board[0].points) === 2, 'comment points count once per video, short comments earn nothing');

// ---------- watching
const ping = async (who, video, seconds, ago) => {
  if (ago) await admin('update watch_clock set last_ping = now() - make_interval(secs => $2) where user_id = $1', [who, ago]);
  return (await as(who, 'select ping_watch($1, $2) done', [video, seconds])).rows[0].done;
};
ok((await ping(id.chi, 'aaaaaaaaaaa', 600)) === false, 'one big claim does not finish a video');
ok((await ping(id.chi, 'aaaaaaaaaaa', 600, 1)) === false, 'claims are capped to real time');
let done = false;
for (let i = 0; i < 16; i++) done = await ping(id.chi, 'aaaaaaaaaaa', 30, 30);
ok(done === true, 'watching 80% finishes a video');
board = (await as(id.bo, 'select * from leaderboard()')).rows;
ok(Number(board.find((r) => r.nickname === 'chi')?.points) === 1, 'a short video is worth 1 point');
await refused('cannot write watch records directly', () => as(id.bo, `insert into watches (user_id, video_id, completed_at) values ($1, 'bbbbbbbbbbb', now())`, [id.bo]));

// ---------- suggestions and votes
await refused('members cannot add videos directly', () => as(id.bo, `insert into videos (id, title, topic) values ('ccccccccccc', 't', 'sound')`));
await refused('members cannot skip the link check', () => as(id.bo, `select suggest($1, 'ccccccccccc', 't', 'c', 'sound', '')`, [id.bo]));
const s = (await admin(`select suggest($1, 'ccccccccccc', 'New video', 'Chan', 'sound', 'teaches foley') id`, [id.asha]))[0].id;
const vote = (n) => as(id[n], 'insert into suggestion_votes (suggestion_id) values ($1)', [s]);
await refused('suggester cannot vote for their own video', () => vote('asha'));
for (const n of ['bo', 'chi']) await vote(n);
await refused('one person cannot vote twice', () => vote('bo'));
ok((await admin(`select 1 from videos where id = 'ccccccccccc'`)).length === 0, 'two people (one voting twice) are not enough');
await vote('dev');
ok((await admin(`select added_points from videos where id = 'ccccccccccc'`))[0]?.added_points === 20, 'the third vote adds it, 20 points in a thin topic');
board = (await as(id.bo, 'select * from leaderboard()')).rows;
ok(Number(board.find((r) => r.nickname === 'asha')?.points) === 22, 'leaderboard adds up comment and upload points');

// ---------- removal
const ask = (n) => as(id[n], `insert into removal_requests (video_id) values ('ccccccccccc')`);
for (const n of ['bo', 'chi', 'dev', 'eli']) await ask(n);
await refused('one person cannot ask twice', () => ask('bo'));
ok((await admin(`select hidden from videos where id = 'ccccccccccc'`))[0].hidden === false, 'four requests do not hide a video');
await ask('fay');
ok((await admin(`select hidden from videos where id = 'ccccccccccc'`))[0].hidden === true, 'the fifth request hides it');
board = (await as(id.bo, 'select * from leaderboard()')).rows;
ok(Number(board.find((r) => r.nickname === 'asha')?.points) === 2, 'points are taken back when a video is removed');
await refused('members cannot restore videos', () => as(id.asha, `select restore_video('ccccccccccc')`));
await as(id.mod, `select restore_video('ccccccccccc')`);
ok((await admin(`select hidden from videos where id = 'ccccccccccc'`))[0].hidden === false, 'moderators can restore');

// ---------- moderation and leaving
await as(id.gus, 'insert into reports (post_id) values ($1)', [post]);
ok((await as(id.mod, 'select * from reports')).rows.length === 1, 'moderators see reports');
await as(id.mod, 'select set_post_hidden($1, true)', [post]);
ok((await as(id.bo, 'select * from posts where id = $1', [post])).rows.length === 0, 'hidden comments disappear for others');
const s2 = (await admin(`select suggest($1, 'ddddddddddd', 'Another', 'Chan', 'sound', '') id`, [id.asha]))[0].id;
await as(id.gus, 'insert into suggestion_votes (suggestion_id) values ($1)', [s2]);
await as(id.gus, `insert into removal_requests (video_id) values ('bbbbbbbbbbb')`);
await as(id.mod, 'insert into blocked (user_id) values ($1)', [id.gus]);
await refused('a blocked person loses access', () => as(id.gus, 'select * from videos'));
await refused('a blocked person cannot keep history', () => as(id.gus, `insert into history (video_id) values ('aaaaaaaaaaa')`));
ok((await admin('select 1 from removal_requests where user_id = $1', [id.gus])).length === 0, "blocking withdraws removal requests");
await refused('a blocked person cannot unblock themself', () => as(id.gus, 'delete from blocked where user_id = $1', [id.gus]));
await refused('moderators cannot be blocked', () => as(id.mod, 'insert into blocked (user_id) values ($1)', [id.mod]));
await refused('a blocked person cannot vote', () => as(id.gus, 'insert into suggestion_votes (suggestion_id) values ($1)', [s2]));
await refused('cannot vote in another name', () => as(id.bo, 'insert into suggestion_votes (suggestion_id, user_id) values ($1, $2)', [s2, id.chi]));
ok((await admin('select 1 from suggestion_votes where suggestion_id = $1', [s2])).length === 0, 'blocking withdraws open votes and none are added');
await refused('a blocked person cannot ask for removal', () => as(id.gus, `insert into removal_requests (video_id) values ('aaaaaaaaaaa')`));

// ---------- earning the vote (the real thresholds)
ok(rules.join() === '3,5,3,7,5,3', 'defaults: 3 to add, 5 to hide, 3 reports, 7 days, 5 videos, cap of 3');
await admin('update settings set vote_after_days = 7, vote_after_watches = 5');
const join = async (n) => {
  id[n] = (await admin('insert into auth.users (email) values ($1) returning id', [`${n}@x.test`]))[0].id;
  await as(id[n], 'insert into profiles (id, full_name, nickname, passing_year) values ($1, $2, $3, 2028)', [id[n], `Full ${n}`, n]);
};
const fillers = ['f1111111111', 'f2222222222', 'f3333333333', 'f4444444444', 'f5555555555'];
for (const v of fillers) await admin(`insert into videos (id, title, topic, duration_sec) values ($1, 'filler', 'editing', 600)`, [v]);
const watched = async (n, count) => {
  for (const v of fillers.slice(0, count)) await admin('insert into watches (user_id, video_id, completed_at) values ($1, $2, now()) on conflict do nothing', [id[n], v]);
};
const aged = (n) => admin(`update profiles set joined_at = now() - interval '8 days' where id = $1`, [id[n]]);
const mayVote = async (n) => (await as(id[n], 'select can_vote() v')).rows[0].v;
for (const n of ['hal', 'ivy', 'jon', 'kim']) await join(n);
await watched('hal', 5);
ok((await mayVote('hal')) === false, 'five videos on day one is not enough');
await aged('ivy');
await watched('ivy', 4);
ok((await mayVote('ivy')) === false, 'a week with four videos is not enough');
await refused('cannot vote before earning it', () => as(id.ivy, 'insert into suggestion_votes (suggestion_id) values ($1)', [s2]));
await refused('cannot ask for removal before earning it', () => as(id.ivy, `insert into removal_requests (video_id) values ('aaaaaaaaaaa')`));
await refused('cannot backdate your joining', () => as(id.ivy, `update profiles set joined_at = now() - interval '1 year' where id = $1`, [id.ivy]));
await refused("cannot ask about another person's vote", () => as(id.ivy, 'select earned_vote($1)', [id.asha]));
await watched('ivy', 5);
ok((await mayVote('ivy')) === true, 'a week and five videos earns the vote');
const status = (await as(id.ivy, 'select * from voting_status()')).rows[0];
ok(status.can_vote && Number(status.watched) === 5 && status.watches_needed === 5, 'members can see their own progress');
ok((await mayVote('mod')) === true, 'moderators vote at once');

// ---------- reports hide a post
const say = async (n) => (await as(id[n], `insert into posts (video_id, kind, body) values ('bbbbbbbbbbb', 'comment', 'something reportable') returning id`)).rows[0].id;
const report = (n, post_id) => as(id[n], 'insert into reports (post_id) values ($1)', [post_id]);
const isHidden = async (post_id) => (await admin('select hidden from posts where id = $1', [post_id]))[0].hidden;
const bad = await say('bo');
for (const n of ['hal', 'jon', 'kim']) await report(n, bad);
ok((await isHidden(bad)) === false, 'reports from people without a vote do not hide');
await report('ivy', bad);
await report('mod', bad);
ok((await isHidden(bad)) === false, 'two counted reports do not hide');
await aged('jon');
await watched('jon', 5);
await aged('kim');
await watched('kim', 5);
const worse = await say('bo');
for (const n of ['ivy', 'jon']) await report(n, worse);
await report('kim', worse);
ok((await isHidden(worse)) === true, 'the third counted report hides');
await as(id.mod, 'select set_post_hidden($1, false)', [worse]);
await report('mod', worse);
ok((await isHidden(worse)) === false, 'once a moderator keeps it, old reports no longer count');
await refused('members cannot dismiss reports', () => as(id.bo, 'update reports set dismissed = true'));
await as(id.bo, `update posts set body = 'now something much worse' where id = $1`, [worse]);
for (const n of ['ivy', 'jon', 'kim']) await report(n, worse);
ok((await isHidden(worse)) === true, 'an edited post can be reported again');

// ---------- the monthly cap on points
await admin('update settings set vote_after_days = 0, vote_after_watches = 0, votes_to_add = 1');
for (const v of ['p1111111111', 'p2222222222', 'p3333333333', 'p4444444444']) {
  const sid = (await admin(`select suggest($1, $2, 'v', 'c', 'sound', '') id`, [id.hal, v]))[0].id;
  await as(id.ivy, 'insert into suggestion_votes (suggestion_id) values ($1)', [sid]);
}
const earned = (await admin('select added_points from videos where added_by = $1 order by id', [id.hal])).map((r) => r.added_points);
ok(earned.join() === '20,20,20,0', 'the fourth video added in a month earns nothing');
await refused('a blocked person cannot suggest', async () => ({ rows: await admin(`select suggest($1, 'p5555555555', 'v', 'c', 'sound', '')`, [id.gus]) }));

// ---------- recommending a video
const rec = (n, video, topic = 'sound') => as(id[n], 'select recommend($1, $2, $3) n', [video, topic, 'teaches foley']);
const mineId = (await rec('kim', 'r1111111111')).rows[0].n;
const stored = (await admin('select * from suggestions where id = $1', [mineId]))[0];
ok(stored.title === 'A title from YouTube' && stored.channel === 'A channel' && stored.suggested_by === id.kim, 'title and channel come from YouTube, in your own name');
await refused('the same video cannot be suggested twice', () => rec('jon', 'r1111111111'));
await refused('not a video id', () => rec('kim', 'x&evil=1'));
await refused('a video YouTube cannot show', () => rec('kim', 'gone1111111'));
await refused('a video already on the site', () => rec('kim', 'aaaaaaaaaaa'));
await refused('an unknown topic', () => rec('kim', 'r2222222222', 'cooking'));
await refused('outsiders cannot recommend', () => as(null, `select recommend('r3333333333', 'sound', '')`));
await refused("cannot remove another's suggestion", () => as(id.jon, 'select drop_suggestion($1)', [mineId]));
await as(id.kim, 'select drop_suggestion($1)', [mineId]);
ok((await admin('select 1 from suggestions where id = $1', [mineId])).length === 0, 'you can withdraw your own');
for (let i = 0; i < 10; i++) await rec('kim', `day${String(i).padStart(8, '0')}`);
await refused('at most ten a day', () => rec('kim', 'r4444444444'));
const theirs = (await admin('select id from suggestions where suggested_by = $1 limit 1', [id.kim]))[0].id;
await as(id.mod, 'select drop_suggestion($1)', [theirs]);
ok((await admin('select 1 from suggestions where id = $1', [theirs])).length === 0, 'moderators can remove any suggestion');
// ---------- blocking puts a member's things away, unblocking brings them back
const blockedChecks = async (label) => {
  await join(`zed${label}`);
  const z = `zed${label}`;
  const video = `z${label}`.padEnd(11, '0');
  const wrote = (await as(id[z], `insert into posts (video_id, kind, body) values ('aaaaaaaaaaa', 'comment', 'A long enough comment to earn points here.') returning id`)).rows[0].id;
  const open = (await rec(z, video)).rows[0].n;
  const sees = async (who) => ({
    post: (await as(id[who], 'select 1 from posts where id = $1', [wrote])).rows.length,
    board: (await as(id[who], 'select 1 from leaderboard() where user_id = $1', [id[z]])).rows.length,
    open: (await as(id[who], 'select 1 from suggestions where id = $1', [open])).rows.length,
  });
  const shows = async (who, post, board, suggestion) => {
    const got = await sees(who);
    return got.post === post && got.board === board && got.open === suggestion;
  };
  ok(await shows('bo', 1, 1, 1), `${label}: before blocking, others see the comment, points and suggestion`);
  await as(id.mod, 'insert into blocked (user_id) values ($1)', [id[z]]);
  ok(await shows('bo', 0, 0, 0), `${label}: blocking hides all three from members`);
  ok(await shows('mod', 1, 0, 0), `${label}: moderators still see the comment`);
  await refused(`${label}: nobody can vote in a blocked member's suggestion`, () => as(id.ivy, 'insert into suggestion_votes (suggestion_id) values ($1)', [open]));
  await as(id.mod, 'delete from blocked where user_id = $1', [id[z]]);
  ok(await shows('bo', 1, 1, 1), `${label}: unblocking brings all three back`);
  await as(id.mod, 'insert into blocked (user_id) values ($1)', [id[z]]);
  await rec('jon', video);
  ok((await admin('select suggested_by from suggestions where video_id = $1', [video])).map((r) => r.suggested_by).join() === id.jon,
    `${label}: someone else can suggest a video a blocked member had suggested`);
  await as(id.mod, 'delete from blocked where user_id = $1', [id[z]]);
};
await blockedChecks('first');
try {
  await admin('select 1');
  await db.exec(sql('./004_suggestions.sql'));
  await db.exec(sql('./004_suggestions.sql'));
  passed++;
  await refused('after 004: outsiders still cannot recommend', () => as(null, `select recommend('r5555555555', 'sound', '')`));
} catch (error) {
  failures.push(`004_suggestions.sql: ${error.message}`);
}

// ---------- keep awake (the exact call site/worker/index.js makes with the publishable key)
const checksBefore = Number((await admin('select checks from keep_awake'))[0].checks);
const awake = (await as(null, 'select keep_awake() at')).rows[0].at;
const afterCheck = (await admin('select * from keep_awake'))[0];
ok(awake && Number(afterCheck.checks) === checksBefore + 1, 'the keep-awake check works for signed-out callers and is counted');
await refused('signed-out callers cannot read the keep-awake table', () => as(null, 'select * from keep_awake'));
await refused('signed-out callers cannot change the keep-awake table', () => as(null, `update keep_awake set checks = 0`));
await refused('members cannot change the keep-awake table', () => as(id.bo, `update keep_awake set last_check = now() - interval '1 year'`));
await refused('signed-out callers still read no videos', () => as(null, 'select * from videos'));
try {
  await admin('select 1');
  await db.exec(sql('./005_keep_awake.sql'));
  await db.exec(sql('./005_keep_awake.sql'));
  ok((await admin('select count(*)::int n from keep_awake'))[0].n === 1, '005 update can be run again and keeps one row');
  ok((await as(null, 'select keep_awake() at')).rows[0].at, 'after 005: the keep-awake check still works');
  await refused('after 005: signed-out callers still cannot read the table', () => as(null, 'select * from keep_awake'));
  await refused('after 005: signed-out callers still cannot call member functions', () => as(null, 'select can_vote()'));
} catch (error) {
  failures.push(`005_keep_awake.sql: ${error.message}`);
}

try {
  await admin('select 1');
  await db.exec(sql('./006_blocked_members.sql'));
  await db.exec(sql('./006_blocked_members.sql'));
  await blockedChecks('after006');
  await refused('after 006: signed-out callers cannot ask who is blocked', () => as(null, 'select is_blocked($1)', [id.bo]));
} catch (error) {
  failures.push(`006_blocked_members.sql: ${error.message}`);
}

// the one-off updates for the live project run cleanly on top of the full schema (and can be run twice)
try {
  await admin('select 1');
  const update = sql('./003_community_rules.sql');
  await db.exec(update);
  await db.exec(update);
  ok((await admin('select votes_to_hide from settings'))[0].votes_to_hide === 5, '003 update can be run again');
  await refused('after 003: outsiders still cannot call can_vote', () => as(null, 'select can_vote()'));
} catch (error) {
  failures.push(`003_community_rules.sql: ${error.message}`);
}

try {
  await admin('select 1');
  const update = readFileSync(new URL('./002_account_sync.sql', import.meta.url), 'utf8');
  await db.exec(update);
  await db.exec(update);
  ok((await as(id.dev, 'select * from history')).rows.length === 1, '002 update keeps existing history');
  await refused('after 002: others still cannot read your history', async () => as(id.eli, 'select * from history'));
} catch (error) {
  failures.push(`002_account_sync.sql: ${error.message}`);
}

// the backup can read every table; members' browsers gain nothing from that
ok((await admin(`select bool_and(has_table_privilege('service_role', format('public.%I', tablename), 'select')) every from pg_tables where schemaname = 'public'`))[0].every, 'the backup role can read every table');
ok((await admin(`select has_table_privilege('anon', 'public.profiles', 'select') p`))[0].p === false, 'signed-out visitors still cannot read profiles');

// the real launch list loads cleanly
try {
  await admin('select 1');
  await db.exec(readFileSync(new URL('./seed.sql', import.meta.url), 'utf8'));
  ok((await admin('select count(*)::int n from videos'))[0].n > 800, 'launch videos load');
} catch (error) {
  if (error.code === 'ENOENT') console.log('(seed.sql not generated: run scripts/11_make_database_seed.py)');
  else failures.push(`seed.sql: ${error.message}`);
}

console.log(`${passed} checks passed, ${failures.length} failed`);
failures.forEach((f) => console.log('  FAILED:', f));
process.exit(failures.length ? 1 : 0);
