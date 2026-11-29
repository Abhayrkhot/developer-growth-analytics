-- migrate:up
create schema if not exists raw;

-- Events pulled from PostHog by the incremental sync (analytics/src/dga_analytics/sync.py).
-- The PostHog event UUID is the key, so re-syncing an overlapping window is a no-op.
create table raw.events (
  uuid         uuid primary key,
  event        text not null,
  distinct_id  text not null,
  ts           timestamptz not null,
  session_id   text,
  properties   jsonb not null,
  ingested_at  timestamptz not null default now()
);
create index events_ts on raw.events (ts);
create index events_distinct_id_ts on raw.events (distinct_id, ts);
create index events_event_ts on raw.events (event, ts);

-- Plan events whose properties violate the tracking plan. Kept, not dropped, so a broken client
-- release shows up as a growing quarantine instead of silently missing data.
create table raw.quarantine (
  uuid         uuid primary key,
  event        text not null,
  distinct_id  text not null,
  ts           timestamptz not null,
  properties   jsonb not null,
  errors       text[] not null,
  ingested_at  timestamptz not null default now()
);

-- Sync progress per source: the newest event timestamp loaded so far.
create table raw.sync_state (
  source       text primary key,
  watermark    timestamptz not null,
  updated_at   timestamptz not null default now(),
  last_loaded  integer not null default 0,
  last_quarantined integer not null default 0
);

-- migrate:down
drop table raw.sync_state;
drop table raw.quarantine;
drop table raw.events;
drop schema raw;
