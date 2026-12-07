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
`);
await db.exec(readFileSync(new URL('./schema.sql', import.meta.url), 'utf8'));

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

// ---------- people
const names = ['asha', 'bo', 'chi', 'dev', 'eli', 'fay', 'gus', 'mod'];
const id = {};
for (const n of names) await admin('insert into invites (email) values ($1)', [`${n}@x.test`]);
for (const n of names) {
  id[n] = (await admin('insert into auth.users (email) values ($1) returning id', [`${n}@x.test`]))[0].id;
  await as(id[n], 'insert into profiles (id, full_name, nickname, passing_year) values ($1, $2, $3, 2028)', [id[n], `Full ${n}`, n]);
}
await admin('insert into moderators values ($1)', [id.mod]);
await admin(`insert into videos (id, title, topic, duration_sec) values
  ('aaaaaaaaaaa', 'Short one', 'editing', 600), ('bbbbbbbbbbb', 'Long one', 'sound', 4000)`);

await refused('an uninvited email cannot sign up', () => db.query(`insert into auth.users (email) values ('stranger@x.test') returning id`));
await refused('signed-out visitors read nothing', () => as(null, 'select * from videos'));

// ---------- privacy
ok((await as(id.bo, 'select nickname from profiles')).rows.length === 8, 'members see nicknames');
await refused('members cannot read full names', () => as(id.bo, 'select full_name from profiles'));
await refused("members cannot fetch another's full name", () => as(id.bo, 'select * from profile_with_name($1)', [id.asha]));
ok((await as(id.mod, 'select * from profile_with_name($1)', [id.asha])).rows[0]?.full_name === 'Full asha', 'moderators see full names');
await refused('members cannot edit another profile', () => as(id.bo, `update profiles set nickname = 'zz' where id = $1`, [id.asha]));
await refused('members cannot make themselves moderator', () => as(id.bo, 'insert into moderators values ($1)', [id.bo]));
await refused('members cannot read the invite list', () => as(id.bo, 'select * from invites'));
await refused('members cannot invite people', () => as(id.bo, `insert into invites (email) values ('friend@x.test')`));

// ---------- likes and lists
await as(id.asha, `insert into reactions (video_id, kind) values ('aaaaaaaaaaa', 'dislike')`);
ok((await as(id.bo, 'select * from reactions')).rows.length === 0, "likes and dislikes of others are private");
ok(Number((await as(id.bo, `select dislike_count('aaaaaaaaaaa') n`)).rows[0].n) === 0, 'members see no dislike count');
ok(Number((await as(id.mod, `select dislike_count('aaaaaaaaaaa') n`)).rows[0].n) === 1, 'moderators see the dislike count');
await refused('cannot react as someone else', () => as(id.bo, `insert into reactions (user_id, video_id, kind) values ($1, 'aaaaaaaaaaa', 'like')`, [id.asha]));
const list = (await as(id.asha, `insert into lists (name) values ('Before your first film') returning id`)).rows[0].id;
await refused("cannot add to another's list", () => as(id.bo, `insert into list_items (list_id, video_id) values ($1, 'aaaaaaaaaaa')`, [list]));
await refused("cannot delete another's list", () => as(id.bo, 'delete from lists where id = $1', [list]));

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
for (const n of ['bo', 'chi', 'dev', 'eli']) await vote(n);
await refused('one person cannot vote twice', () => vote('bo'));
ok((await admin(`select 1 from videos where id = 'ccccccccccc'`)).length === 0, 'four people (one voting twice) are not enough');
await vote('fay');
ok((await admin(`select added_points from videos where id = 'ccccccccccc'`))[0]?.added_points === 20, 'the fifth vote adds it, 20 points in a thin topic');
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
await admin(`delete from invites where email = 'gus@x.test'`);
await refused('removing an invite removes access', () => as(id.gus, 'select * from videos'));
const s2 = (await admin(`select suggest($1, 'ddddddddddd', 'Another', 'Chan', 'sound', '') id`, [id.asha]))[0].id;
await refused('a removed person cannot vote', () => as(id.gus, 'insert into suggestion_votes (suggestion_id) values ($1)', [s2]));
await refused('cannot vote in another name', () => as(id.bo, 'insert into suggestion_votes (suggestion_id, user_id) values ($1, $2)', [s2, id.chi]));
ok((await admin('select 1 from suggestion_votes where suggestion_id = $1', [s2])).length === 0, 'no stray votes were stored');
await refused('a removed person cannot ask for removal', () => as(id.gus, `insert into removal_requests (video_id) values ('aaaaaaaaaaa')`));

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
