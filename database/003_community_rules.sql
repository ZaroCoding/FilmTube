-- FilmTube update 003: community rules agreed on 2026-12-08.
-- Paste ONCE into the Supabase SQL editor and press Run. Safe to run again.
-- schema.sql already contains the same rules.

begin;

alter table settings drop column if exists votes_needed;
alter table settings add column if not exists votes_to_add int not null default 3 check (votes_to_add between 1 and 50);
alter table settings add column if not exists votes_to_hide int not null default 5 check (votes_to_hide between 1 and 50);
alter table settings add column if not exists reports_to_hide int not null default 3 check (reports_to_hide between 1 and 50);
alter table settings add column if not exists vote_after_days int not null default 7 check (vote_after_days between 0 and 365);
alter table settings add column if not exists vote_after_watches int not null default 5 check (vote_after_watches between 0 and 100);
alter table settings add column if not exists monthly_point_cap int not null default 3 check (monthly_point_cap between 0 and 100);
alter table reports add column if not exists dismissed boolean not null default false;

-- Voting is earned: days since joining and videos really watched. Moderators vote at once.
create or replace function earned_vote(who uuid) returns boolean language sql stable security definer set search_path = public as $$
  select exists (
    select 1 from profiles p, settings s
    where p.id = who and not exists (select 1 from blocked b where b.user_id = who) and (
      exists (select 1 from moderators m where m.user_id = who)
      or (p.joined_at <= now() - make_interval(days => s.vote_after_days)
          and (select count(*) from watches w where w.user_id = who and w.completed_at is not null) >= s.vote_after_watches)))
$$;
create or replace function can_vote() returns boolean language sql stable security definer set search_path = public as
$$ select earned_vote(auth.uid()) $$;
-- So the site can say what is still missing.
create or replace function voting_status() returns table (can_vote boolean, joined_at timestamptz, watched bigint, days_needed int, watches_needed int)
language sql stable security definer set search_path = public as $$
  select earned_vote(p.id), p.joined_at,
         (select count(*) from watches w where w.user_id = p.id and w.completed_at is not null),
         s.vote_after_days, s.vote_after_watches
  from profiles p, settings s where p.id = auth.uid() and is_member()
$$;

create or replace function count_vote() returns trigger language plpgsql security definer set search_path = public as $$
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

create or replace function count_removal() returns trigger language plpgsql security definer set search_path = public as $$
begin
  perform 1 from videos where id = new.video_id for update;
  if (select count(*) from removal_requests where video_id = new.video_id) >= (select votes_to_hide from settings) then
    update videos set hidden = true where id = new.video_id;
  end if;
  return null;
end $$;

-- A note or comment is hidden once enough people who have earned their vote report it.
create or replace function count_report() returns trigger language plpgsql security definer set search_path = public as $$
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
create or replace function reopen_reports() returns trigger language plpgsql security definer set search_path = public as $$
begin
  delete from reports where post_id = new.id and dismissed;
  return null;
end $$;

drop trigger if exists count_report on reports;
drop trigger if exists reopen_reports on posts;
create trigger count_report after insert on reports for each row execute function count_report();
create trigger reopen_reports after update of body on posts for each row
  when (old.body is distinct from new.body) execute function reopen_reports();

create or replace function suggest(who uuid, video text, video_title text, video_channel text, video_topic text, reason text)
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

create or replace function set_post_hidden(post bigint, hide boolean) returns void language plpgsql security definer set search_path = public as $$
begin
  if not is_moderator() then raise exception 'Moderators only'; end if;
  update posts set hidden = hide where id = post;
  -- showing it again settles the reports so far
  if not hide then update reports set dismissed = true where post_id = post; end if;
end $$;

-- new functions start open to everyone: close them, then open the two the site calls
revoke execute on function earned_vote(uuid), can_vote(), voting_status(), count_report(), reopen_reports() from public, anon, authenticated;
grant execute on function can_vote(), voting_status() to authenticated;

drop policy if exists own_new on suggestion_votes;
create policy own_new on suggestion_votes for insert to authenticated with check (can_vote() and user_id = auth.uid());
drop policy if exists own_new on removal_requests;
create policy own_new on removal_requests for insert to authenticated with check (can_vote() and user_id = auth.uid());

commit;
