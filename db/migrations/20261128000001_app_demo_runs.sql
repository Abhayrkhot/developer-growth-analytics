-- migrate:up
create schema if not exists app;

-- One row per demo run, written by the demo service. Activation is counted from this table,
-- so it does not depend on browser events reaching the analytics collector.
create table app.demo_runs (
  run_id          uuid primary key,
  session_id      uuid not null,
  distinct_id     text not null check (length(distinct_id) between 1 and 128),
  demo            text not null check (demo in ('router', 'retrieval', 'quantize')),
  input_kind      text not null check (input_kind in ('example', 'custom')),
  status          text not null check (status in ('succeeded', 'failed')),
  error_kind      text check (
                    error_kind in ('invalid_input', 'rate_limited', 'overloaded', 'timeout', 'internal')
                  ),
  latency_ms      real not null check (latency_ms >= 0),
  queue_ms        real check (queue_ms >= 0),
  batch_size      smallint check (batch_size >= 1),
  cache_hit       boolean not null default false,
  service_version text not null,
  created_at      timestamptz not null default now(),
  check ((status = 'failed') = (error_kind is not null))
);

create index demo_runs_created_at on app.demo_runs (created_at);
create index demo_runs_distinct_id on app.demo_runs (distinct_id, created_at);

-- migrate:down
drop table app.demo_runs;
drop schema app;
