-- FilmTube update 004: suggesting videos.
-- Paste ONCE into the Supabase SQL editor and press Run. Safe to run again.
-- schema.sql already contains the same rules.

begin;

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

revoke execute on function recommend(text, text, text), drop_suggestion(bigint) from public, anon, authenticated;
grant execute on function recommend(text, text, text), drop_suggestion(bigint) to authenticated;

commit;
