-- FilmTube update 002: keep likes, watch later, watched, history and own lists in members' accounts.
-- schema.sql already ran on the live project; paste this ONCE into the Supabase SQL editor and press Run.
-- Safe to run again: it changes nothing the second time. schema.sql already contains the same rules.

begin;

-- when a like or dislike was given, so "Liked" keeps its order on every device
alter table reactions add column if not exists reacted_at timestamptz not null default now();

-- Videos you opened, newest first; one row per video (opening it again moves it to the top).
create table if not exists history (
  user_id uuid not null default auth.uid() references auth.users on delete cascade,
  video_id text not null references videos on delete cascade,
  visited_at timestamptz not null default now(),
  primary key (user_id, video_id)
);

-- Supabase gives new tables broad default rights: start from nothing, then grant exactly what members need.
revoke all on history from anon, authenticated;
alter table history enable row level security;
-- the browser saves a visit with an upsert, which updates every column it sends
grant select, insert (video_id, visited_at), update (video_id, visited_at), delete on history to authenticated;

drop policy if exists own on history;
create policy own on history for all to authenticated
  using (is_member() and user_id = auth.uid()) with check (is_member() and user_id = auth.uid());

commit;
