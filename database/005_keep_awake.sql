-- FilmTube update 005: the daily "keep awake" check, and read access for backups.
-- Paste ONCE into the Supabase SQL editor and press Run. Safe to run again.
-- schema.sql already contains the same rules.
--
-- A free Supabase project is paused after a week without database activity.
-- The site's Cloudflare Worker calls keep_awake() a few times a day (site/worker/index.js);
-- each call is a real database request and notes the time, so you can see the last
-- check in the Table Editor (table keep_awake). It can do nothing else.

begin;

create table if not exists keep_awake (
  id boolean primary key default true check (id),
  last_check timestamptz not null default now(),
  checks bigint not null default 0
);
insert into keep_awake default values on conflict (id) do nothing;
alter table keep_awake enable row level security;
revoke all on keep_awake from public, anon, authenticated;

create or replace function keep_awake() returns timestamptz
language sql security definer set search_path = public as $$
  update keep_awake set last_check = now(), checks = checks + 1 where id returning last_check
$$;
revoke execute on function keep_awake() from public, anon, authenticated;
grant execute on function keep_awake() to anon;

-- the backup script (scripts/12_backup_members.py) reads with the secret key, which acts as service_role
grant select on all tables in schema public to service_role;

commit;
