-- FilmTube database for Supabase. Every rule is enforced here, not in the browser.
-- Run once in the Supabase SQL editor, then run seed.sql.

-- ---------------------------------------------------------------- tables
create table settings (
  id boolean primary key default true check (id),
  votes_to_add int not null default 3 check (votes_to_add between 1 and 50),
  votes_to_hide int not null default 5 check (votes_to_hide between 1 and 50),
  reports_to_hide int not null default 3 check (reports_to_hide between 1 and 50),
  vote_after_days int not null default 7 check (vote_after_days between 0 and 365),
  vote_after_watches int not null default 5 check (vote_after_watches between 0 and 100),
  monthly_point_cap int not null default 3 check (monthly_point_cap between 0 and 100)
);
insert into settings default values;

create table moderators (user_id uuid primary key references auth.users on delete cascade);

create table profiles (
  id uuid primary key references auth.users on delete cascade,
  full_name text not null check (char_length(full_name) between 2 and 80),
  nickname text not null check (char_length(nickname) between 2 and 30),
  passing_year int not null check (passing_year between 1950 and 2100),
  joined_at timestamptz not null default now()
);

-- Anyone with a Google account may register; moderators can block people.
create table blocked (
  user_id uuid primary key references auth.users on delete cascade,
  blocked_at timestamptz not null default now()
);

create table videos (
  id text primary key check (id ~ '^[A-Za-z0-9_-]{11}$'),
  title text not null,
  channel text not null default '',
  topic text not null,
  duration_sec int,                    -- unknown for member-added videos until first played
  added_by uuid references auth.users on delete set null,   -- null = part of the launch list
  added_at timestamptz,
  added_points int not null default 0,
  hidden boolean not null default false
);

create table reactions (
  user_id uuid not null default auth.uid() references auth.users on delete cascade,
  video_id text not null references videos on delete cascade,
  kind text not null check (kind in ('like', 'dislike')),
  reacted_at timestamptz not null default now(),
  primary key (user_id, video_id)
);

create table saves (
  user_id uuid not null default auth.uid() references auth.users on delete cascade,
  video_id text not null references videos on delete cascade,
  kind text not null check (kind in ('later', 'seen')),
  saved_at timestamptz not null default now(),
  primary key (user_id, video_id, kind)
);

-- Videos you opened, newest first; one row per video (opening it again moves it to the top).
create table history (
  user_id uuid not null default auth.uid() references auth.users on delete cascade,
  video_id text not null references videos on delete cascade,
  visited_at timestamptz not null default now(),
  primary key (user_id, video_id)
);

create table watches (
  user_id uuid not null references auth.users on delete cascade,
  video_id text not null references videos on delete cascade,
  played_sec int not null default 0,
  completed_at timestamptz,
  primary key (user_id, video_id)
);
create table watch_clock (
  user_id uuid primary key references auth.users on delete cascade,
  last_ping timestamptz not null
);

create table posts (
  id bigint generated always as identity primary key,
  video_id text not null references videos on delete cascade,
  user_id uuid not null default auth.uid() references profiles on delete cascade,
  kind text not null check (kind in ('note', 'comment')),
  body text not null check (char_length(btrim(body)) between 1 and 1000),
  hidden boolean not null default false,
  created_at timestamptz not null default now(),
  check (kind = 'comment' or char_length(body) <= 200)
);

create table reports (
  post_id bigint not null references posts on delete cascade,
  user_id uuid not null default auth.uid() references auth.users on delete cascade,
  created_at timestamptz not null default now(),
  dismissed boolean not null default false,   -- a moderator looked and kept the post
  primary key (post_id, user_id)
);

create table lists (
  id bigint generated always as identity primary key,
  owner uuid not null default auth.uid() references profiles on delete cascade,
  name text not null check (char_length(btrim(name)) between 1 and 60),
  created_at timestamptz not null default now()
);
create table list_items (
  list_id bigint not null references lists on delete cascade,
  video_id text not null references videos on delete cascade,
  added_at timestamptz not null default now(),
  primary key (list_id, video_id)
);

create table suggestions (
  id bigint generated always as identity primary key,
  video_id text not null check (video_id ~ '^[A-Za-z0-9_-]{11}$'),
  title text not null,
  channel text not null default '',
  topic text not null,
  why text not null default '' check (char_length(why) <= 200),
  suggested_by uuid not null references profiles on delete cascade,
  created_at timestamptz not null default now(),
  added_at timestamptz
);
create unique index one_open_suggestion on suggestions (video_id) where added_at is null;

create table suggestion_votes (
  suggestion_id bigint not null references suggestions on delete cascade,
  user_id uuid not null default auth.uid() references auth.users on delete cascade,
  primary key (suggestion_id, user_id)
);

create table removal_requests (
  video_id text not null references videos on delete cascade,
  user_id uuid not null default auth.uid() references auth.users on delete cascade,
  primary key (video_id, user_id)
);

-- ---------------------------------------------------------------- who is who
create function can_register() returns boolean language sql stable security definer set search_path = public as
$$ select auth.uid() is not null and not exists (select 1 from blocked where user_id = auth.uid()) $$;

-- A member has registered (filled in their profile) and is not blocked.
create function is_member() returns boolean language sql stable security definer set search_path = public as
$$ select can_register() and exists (select 1 from profiles where id = auth.uid()) $$;

create function is_moderator() returns boolean language sql stable security definer set search_path = public as
$$ select is_member() and exists (select 1 from moderators where user_id = auth.uid()) $$;

-- What a blocked person wrote or suggested is put away until they are unblocked.
create function is_blocked(who uuid) returns boolean language sql stable security definer set search_path = public as
$$ select exists (select 1 from blocked where user_id = who) $$;

-- Voting is earned: days since joining and videos really watched. Moderators vote at once.
create function earned_vote(who uuid) returns boolean language sql stable security definer set search_path = public as $$
  select exists (
    select 1 from profiles p, settings s
    where p.id = who and not exists (select 1 from blocked b where b.user_id = who) and (
      exists (select 1 from moderators m where m.user_id = who)
      or (p.joined_at <= now() - make_interval(days => s.vote_after_days)
          and (select count(*) from watches w where w.user_id = who and w.completed_at is not null) >= s.vote_after_watches)))
$$;
create function can_vote() returns boolean language sql stable security definer set search_path = public as
$$ select earned_vote(auth.uid()) $$;
-- So the site can say what is still missing.
create function voting_status() returns table (can_vote boolean, joined_at timestamptz, watched bigint, days_needed int, watches_needed int)
language sql stable security definer set search_path = public as $$
  select earned_vote(p.id), p.joined_at,
         (select count(*) from watches w where w.user_id = p.id and w.completed_at is not null),
         s.vote_after_days, s.vote_after_watches
  from profiles p, settings s where p.id = auth.uid() and is_member()
$$;

-- Full names: only your own, or anyone's for moderators.
create function profile_with_name(who uuid default auth.uid()) returns setof profiles
language sql stable security definer set search_path = public as
$$ select * from profiles where id = who and is_member() and (who = auth.uid() or is_moderator()) $$;

-- ---------------------------------------------------------------- votes
-- Checked before the vote is stored (the row rules below still apply to it).
create function check_vote() returns trigger language plpgsql security definer set search_path = public as $$
declare s suggestions;
begin
  select * into s from suggestions where id = new.suggestion_id for update;
  if s.added_at is not null then raise exception 'Already added'; end if;
  if s.suggested_by = new.user_id then raise exception 'You cannot vote for your own suggestion'; end if;
  if is_blocked(s.suggested_by) then raise exception 'That suggestion is not open'; end if;
  return new;
end $$;
create trigger check_vote before insert on suggestion_votes for each row execute function check_vote();

create function count_vote() returns trigger language plpgsql security definer set search_path = public as $$
declare s suggestions; rules settings; thin boolean; earning int;
begin
  select * into s from suggestions where id = new.suggestion_id;
  select * into rules from settings;
  if (select count(*) from suggestion_votes where suggestion_id = s.id) >= rules.votes_to_add then
    perform 1 from profiles where id = s.suggested_by for update;   -- one at a time, so the monthly cap holds
    select count(*) < 50 into thin from videos where topic = s.topic and not hidden;
    select count(*) into earning from videos where added_by = s.suggested_by and added_points > 0
      and date_trunc('month', added_at at time zone 'Asia/Kolkata') = date_trunc('month', now() at time zone 'Asia/Kolkata');
    insert into videos (id, title, channel, topic, added_by, added_at, added_points)
    values (s.video_id, s.title, s.channel, s.topic, s.suggested_by, now(),
            case when earning >= rules.monthly_point_cap then 0 when thin then 20 else 10 end)
    on conflict (id) do nothing;
    update suggestions set added_at = now() where id = s.id;
  end if;
  return null;
end $$;
create trigger count_vote after insert on suggestion_votes for each row execute function count_vote();

create function count_removal() returns trigger language plpgsql security definer set search_path = public as $$
begin
  perform 1 from videos where id = new.video_id for update;
  if (select count(*) from removal_requests where video_id = new.video_id) >= (select votes_to_hide from settings) then
    update videos set hidden = true where id = new.video_id;
  end if;
  return null;
end $$;
create trigger count_removal after insert on removal_requests for each row execute function count_removal();

-- A note or comment is hidden once enough people who have earned their vote report it.
create function count_report() returns trigger language plpgsql security definer set search_path = public as $$
begin
  perform 1 from posts where id = new.post_id for update;
  if (select count(*) from reports r join posts p on p.id = r.post_id
      where r.post_id = new.post_id and not r.dismissed and r.user_id <> p.user_id and earned_vote(r.user_id))
     >= (select reports_to_hide from settings) then
    update posts set hidden = true where id = new.post_id;
  end if;
  return null;
end $$;
-- Rewriting a note or comment a moderator had cleared lets people report it again.
create function reopen_reports() returns trigger language plpgsql security definer set search_path = public as $$
begin
  delete from reports where post_id = new.id and dismissed;
  return null;
end $$;
create trigger count_report after insert on reports for each row execute function count_report();
create trigger reopen_reports after update of body on posts for each row
  when (old.body is distinct from new.body) execute function reopen_reports();

-- Blocking someone also withdraws their open votes and removal requests.
create function drop_blocked_votes() returns trigger language plpgsql security definer set search_path = public as $$
begin
  delete from suggestion_votes v using suggestions s
    where v.suggestion_id = s.id and s.added_at is null and v.user_id = new.user_id;
  delete from removal_requests where user_id = new.user_id;
  return null;
end $$;
create trigger drop_blocked_votes after insert on blocked for each row execute function drop_blocked_votes();

-- Called only by the server function that has checked the link with YouTube.
create function suggest(who uuid, video text, video_title text, video_channel text, video_topic text, reason text)
returns bigint language plpgsql security definer set search_path = public as $$
declare new_id bigint;
begin
  if not exists (select 1 from profiles where id = who) or exists (select 1 from blocked where user_id = who) then
    raise exception 'Members only';
  end if;
  if exists (select 1 from videos where id = video) then raise exception 'Already on FilmTube'; end if;
  if not exists (select 1 from videos where topic = video_topic) then raise exception 'Unknown topic'; end if;
  insert into suggestions (video_id, title, channel, topic, why, suggested_by)
  values (video, video_title, video_channel, video_topic, coalesce(reason, ''), who) returning id into new_id;
  return new_id;
end $$;

-- The database itself asks YouTube whether a suggested video exists and may be shown here.
create schema if not exists extensions;
do $$ begin
  if exists (select 1 from pg_available_extensions where name = 'http') then
    create extension if not exists http with schema extensions;
  end if;
end $$;

create or replace function recommend(video text, video_topic text, reason text default '') returns bigint
language plpgsql security definer set search_path = public as $$
declare code int; answer text; details json;
begin
  if not is_member() then raise exception 'Members only'; end if;
  if video is null or video !~ '^[A-Za-z0-9_-]{11}$' then raise exception 'That is not a YouTube video link'; end if;
  if exists (select 1 from videos where id = video) then raise exception 'Already on FilmTube'; end if;
  -- a blocked member's hidden suggestion must not stop someone else suggesting the video
  delete from suggestions where video_id = video and added_at is null and is_blocked(suggested_by);
  if exists (select 1 from suggestions where video_id = video and added_at is null) then raise exception 'Someone has already suggested it'; end if;
  if not exists (select 1 from videos where topic = video_topic) then raise exception 'Unknown topic'; end if;
  if (select count(*) from suggestions where suggested_by = auth.uid() and created_at > now() - interval '1 day') >= 10 then
    raise exception 'That is enough for one day. Try again tomorrow';
  end if;
  -- the address is fixed; only the checked 11-character id comes from the member
  select r.status, r.content into code, answer
    from extensions.http_get('https://www.youtube.com/oembed?format=json&url=https%3A%2F%2Fwww.youtube.com%2Fwatch%3Fv%3D' || video) r;
  if code is distinct from 200 then raise exception 'YouTube cannot show that video here. It may be private, removed or not embeddable'; end if;
  details := answer::json;
  return suggest(auth.uid(), video, details ->> 'title', coalesce(details ->> 'author_name', ''), video_topic, left(coalesce(reason, ''), 200));
end $$;

-- You can withdraw your own open suggestion; moderators can remove any.
create or replace function drop_suggestion(which bigint) returns void language plpgsql security definer set search_path = public as $$
begin
  delete from suggestions where id = which and added_at is null and is_member() and (suggested_by = auth.uid() or is_moderator());
  if not found then raise exception 'You cannot remove that suggestion'; end if;
end $$;

-- ---------------------------------------------------------------- watching
-- The player calls this when it starts and about every 30 seconds while playing.
-- Time is credited no faster than twice real time, across all videos at once.
create function ping_watch(video text, seconds int, length_sec int default null) returns boolean
language plpgsql security definer set search_path = public as $$
declare me uuid := auth.uid(); before timestamptz; credit int; need int; w watches;
begin
  if not is_member() then raise exception 'Members only'; end if;
  select last_ping into before from watch_clock where user_id = me for update;
  insert into watch_clock values (me, now()) on conflict (user_id) do update set last_ping = now();
  credit := greatest(0, least(seconds, 60, coalesce(floor(extract(epoch from now() - before) * 2), 0)));
  update videos set duration_sec = greatest(length_sec, 180) where id = video and duration_sec is null and length_sec is not null;
  insert into watches (user_id, video_id, played_sec) values (me, video, credit)
  on conflict (user_id, video_id) do update set played_sec = watches.played_sec + excluded.played_sec
  returning * into w;
  select ceil(duration_sec * 0.8) into need from videos where id = video;
  if w.completed_at is null and need is not null and w.played_sec >= need then
    update watches set completed_at = now() where user_id = me and video_id = video;
    insert into saves (user_id, video_id, kind) values (me, video, 'seen') on conflict do nothing;
    return true;
  end if;
  return w.completed_at is not null;
end $$;

-- ---------------------------------------------------------------- counts and leaderboard
create function like_count(video text) returns bigint language sql stable security definer set search_path = public as
$$ select count(*) from reactions where video_id = video and kind = 'like' and is_member() $$;

create function dislike_count(video text) returns bigint language sql stable security definer set search_path = public as
$$ select count(*) from reactions where video_id = video and kind = 'dislike' and is_moderator() $$;

create function leaderboard(since timestamptz default '-infinity')
returns table (user_id uuid, nickname text, passing_year int, watched bigint, commented bigint, added bigint, points bigint)
language sql stable security definer set search_path = public as $$
  with w as (
    select w.user_id, count(*) n,
           sum(case when v.duration_sec < 1200 then 1 when v.duration_sec <= 3600 then 2 else 3 end) p
    from watches w join videos v on v.id = w.video_id
    where w.completed_at >= since group by w.user_id),
  c as (   -- once per video: the first visible note or comment of 30 characters or more
    select t.user_id, count(*) n, count(*) * 2 p
    from (select p.user_id, p.video_id, min(p.created_at) first_at from posts p
          where not p.hidden and char_length(btrim(p.body)) >= 30 group by p.user_id, p.video_id) t
    where t.first_at >= since group by t.user_id),
  a as (
    select added_by user_id, count(*) n, sum(added_points) p from videos
    where added_by is not null and not hidden and added_at >= since group by added_by)
  select pr.id, pr.nickname, pr.passing_year,
         coalesce(w.n, 0), coalesce(c.n, 0), coalesce(a.n, 0),
         (coalesce(w.p, 0) + coalesce(c.p, 0) + coalesce(a.p, 0))::bigint
  from profiles pr
  left join w on w.user_id = pr.id left join c on c.user_id = pr.id left join a on a.user_id = pr.id
  where is_member() and not is_blocked(pr.id) and coalesce(w.p, 0) + coalesce(c.p, 0) + coalesce(a.p, 0) > 0
  order by 7 desc, pr.nickname
$$;

-- ---------------------------------------------------------------- moderator actions
create function set_post_hidden(post bigint, hide boolean) returns void language plpgsql security definer set search_path = public as $$
begin
  if not is_moderator() then raise exception 'Moderators only'; end if;
  update posts set hidden = hide where id = post;
  -- showing it again settles the reports so far
  if not hide then update reports set dismissed = true where post_id = post; end if;
end $$;

create function restore_video(video text) returns void language plpgsql security definer set search_path = public as $$
begin
  if not is_moderator() then raise exception 'Moderators only'; end if;
  delete from removal_requests where video_id = video;
  update videos set hidden = false where id = video;
end $$;

-- ---------------------------------------------------------------- keep awake
-- A free project is paused after a quiet week; the site's Worker calls keep_awake()
-- a few times a day (site/worker/index.js). It only notes the time of the check.
create table keep_awake (
  id boolean primary key default true check (id),
  last_check timestamptz not null default now(),
  checks bigint not null default 0
);
insert into keep_awake default values;

create function keep_awake() returns timestamptz language sql security definer set search_path = public as $$
  update keep_awake set last_check = now(), checks = checks + 1 where id returning last_check
$$;

-- ---------------------------------------------------------------- permissions
-- Start from nothing, then grant exactly what members need.
revoke all on all tables in schema public from anon, authenticated;
revoke execute on all functions in schema public from public, anon, authenticated;

do $$ declare t text; begin
  for t in select tablename from pg_tables where schemaname = 'public' loop
    execute format('alter table %I enable row level security', t);
  end loop;
end $$;

grant execute on function is_blocked(uuid), can_vote(), voting_status(), can_register(), is_member(), is_moderator(), profile_with_name(uuid), ping_watch(text, int, int),
  like_count(text), dislike_count(text), leaderboard(timestamptz), set_post_hidden(bigint, boolean),
  restore_video(text) to authenticated;
grant execute on function suggest(uuid, text, text, text, text, text) to service_role;
-- the only thing signed-out callers (the Worker's publishable key) may do
grant execute on function keep_awake() to anon;

grant select on settings, videos, posts, reports, lists, list_items, suggestions, suggestion_votes,
  removal_requests, reactions, saves, watches, blocked, moderators to authenticated;
grant select (id, nickname, passing_year, joined_at) on profiles to authenticated;
grant insert (id, full_name, nickname, passing_year), update (full_name, nickname, passing_year) on profiles to authenticated;
grant insert (video_id, kind), update (kind), delete on reactions to authenticated;
grant insert (video_id, kind), delete on saves to authenticated;
-- the browser saves a visit with an upsert, which updates every column it sends
grant select, insert (video_id, visited_at), update (video_id, visited_at), delete on history to authenticated;
grant insert (video_id, kind, body), update (body), delete on posts to authenticated;
grant insert (post_id) on reports to authenticated;
grant insert (name), update (name), delete on lists to authenticated;
grant insert (list_id, video_id), delete on list_items to authenticated;
grant insert (suggestion_id), delete on suggestion_votes to authenticated;
grant insert (video_id) on removal_requests to authenticated;
grant insert (user_id), delete on blocked to authenticated;

create policy read on settings for select to authenticated using (is_member());
create policy read on videos for select to authenticated using (is_member());

create policy read on profiles for select to authenticated using (is_member());
create policy own_new on profiles for insert to authenticated with check (can_register() and id = auth.uid());
create policy own_edit on profiles for update to authenticated using (is_member() and id = auth.uid()) with check (id = auth.uid());

create policy own on reactions for all to authenticated using (is_member() and user_id = auth.uid()) with check (is_member() and user_id = auth.uid());
create policy own on saves for all to authenticated using (is_member() and user_id = auth.uid()) with check (is_member() and user_id = auth.uid());
create policy own on history for all to authenticated using (is_member() and user_id = auth.uid()) with check (is_member() and user_id = auth.uid());
create policy own_read on watches for select to authenticated using (is_member() and user_id = auth.uid());

create policy read on posts for select to authenticated
  using (is_member() and ((not hidden and not is_blocked(user_id)) or user_id = auth.uid() or is_moderator()));
create policy own_new on posts for insert to authenticated with check (is_member() and user_id = auth.uid());
create policy own_edit on posts for update to authenticated using (is_member() and user_id = auth.uid()) with check (user_id = auth.uid());
create policy own_or_mod_delete on posts for delete to authenticated using (is_member() and (user_id = auth.uid() or is_moderator()));

create policy report on reports for insert to authenticated with check (is_member() and user_id = auth.uid());
create policy mod_read on reports for select to authenticated using (is_moderator() or user_id = auth.uid());

create policy read on lists for select to authenticated using (is_member());
create policy own_new on lists for insert to authenticated with check (is_member() and owner = auth.uid());
create policy own_edit on lists for update to authenticated using (is_member() and owner = auth.uid()) with check (owner = auth.uid());
create policy own_delete on lists for delete to authenticated using (is_member() and (owner = auth.uid() or is_moderator()));

create policy read on list_items for select to authenticated using (is_member());
create policy own_new on list_items for insert to authenticated
  with check (is_member() and exists (select 1 from lists l where l.id = list_id and l.owner = auth.uid()));
create policy own_delete on list_items for delete to authenticated
  using (is_member() and exists (select 1 from lists l where l.id = list_id and l.owner = auth.uid()));

create policy read on suggestions for select to authenticated using (is_member() and (added_at is not null or not is_blocked(suggested_by)));
create policy read on suggestion_votes for select to authenticated using (is_member());
create policy own_new on suggestion_votes for insert to authenticated with check (can_vote() and user_id = auth.uid());
create policy own_delete on suggestion_votes for delete to authenticated using (is_member() and user_id = auth.uid());

create policy read on removal_requests for select to authenticated using (is_member());
create policy own_new on removal_requests for insert to authenticated with check (can_vote() and user_id = auth.uid());

create policy mods on blocked for all to authenticated using (is_moderator())
  with check (is_moderator() and not exists (select 1 from moderators m where m.user_id = blocked.user_id));
create policy mod_read on moderators for select to authenticated using (is_moderator() or user_id = auth.uid());

revoke execute on function recommend(text, text, text), drop_suggestion(bigint) from public, anon, authenticated;
grant execute on function recommend(text, text, text), drop_suggestion(bigint) to authenticated;

-- the backup script (scripts/12_backup_members.py) reads with the secret key, which acts as service_role
grant select on all tables in schema public to service_role;
