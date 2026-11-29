-- One row per visitor seen by either the browser collector or the demo service.
-- Visitors whose browsers block analytics appear only through their demo runs.
with first_event as (
    select distinct on (distinct_id)
        distinct_id,
        ts as first_seen_at,
        ft_source,
        ft_medium,
        ft_campaign,
        ft_referrer_domain,
        ft_landing_path
    from {{ ref('stg_events') }}
    order by distinct_id, ts
),

runs as (
    select
        distinct_id,
        min(created_at) as first_run_at,
        min(created_at) filter (where status = 'succeeded') as first_success_at,
        count(*) as runs,
        count(*) filter (where status = 'succeeded') as successful_runs
    from {{ ref('stg_demo_runs') }}
    group by distinct_id
),

ids as (
    select distinct_id from first_event
    union
    select distinct_id from runs
)

select
    ids.distinct_id,
    coalesce(f.first_seen_at, r.first_run_at) as first_seen_at,
    f.distinct_id is null as client_events_missing,
    case
        when f.distinct_id is null then 'unknown'
        else {{ channel('f.ft_source', 'f.ft_medium', 'f.ft_campaign', 'f.ft_referrer_domain') }}
    end as channel,
    case
        when f.ft_landing_path like '/posts/%' then substr(f.ft_landing_path, 8)
    end as landing_slug,
    coalesce(r.runs, 0) as runs,
    coalesce(r.successful_runs, 0) as successful_runs,
    r.first_run_at,
    r.first_success_at
from ids
left join first_event as f on f.distinct_id = ids.distinct_id
left join runs as r on r.distinct_id = ids.distinct_id
