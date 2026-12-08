-- Run once in the Supabase SQL editor (safe to run twice).
-- Hides a blocked member's notes, comments, leaderboard line and waiting suggestions
-- until they are unblocked. Nothing is deleted by blocking.

create or replace function is_blocked(who uuid) returns boolean language sql stable security definer set search_path = public as
$$ select exists (select 1 from blocked where user_id = who) $$;

create or replace function check_vote() returns trigger language plpgsql security definer set search_path = public as $$
declare s suggestions;
begin
  select * into s from suggestions where id = new.suggestion_id for update;
  if s.added_at is not null then raise exception 'Already added'; end if;
  if s.suggested_by = new.user_id then raise exception 'You cannot vote for your own suggestion'; end if;
  if is_blocked(s.suggested_by) then raise exception 'That suggestion is not open'; end if;
  return new;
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

create or replace function leaderboard(since timestamptz default '-infinity')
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

drop policy if exists read on posts;
create policy read on posts for select to authenticated
  using (is_member() and ((not hidden and not is_blocked(user_id)) or user_id = auth.uid() or is_moderator()));

drop policy if exists read on suggestions;
create policy read on suggestions for select to authenticated using (is_member() and (added_at is not null or not is_blocked(suggested_by)));

revoke execute on function is_blocked(uuid) from public, anon, authenticated;
grant execute on function is_blocked(uuid) to authenticated, service_role;
