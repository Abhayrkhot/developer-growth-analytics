-- One row per visitor: how far through the developer journey they got.
-- Activation is from the service's run log, so it counts readers whose browsers block analytics.
with steps as (
    select
        distinct_id,
        bool_or(event = 'article_viewed') as viewed_article,
        bool_or(event = 'demo_impression') as saw_demo,
        bool_or(event = 'demo_interacted') as interacted,
        bool_or(event = 'demo_run_requested') as requested_run,
        bool_or(event = 'article_read') as read_article,
        bool_or(event = 'code_copied') as copied_code,
        bool_or(event = 'repo_clicked') as clicked_repo,
        bool_or(event = 'article_shared') as shared_article,
        min(ts) filter (where event = 'demo_impression') as first_impression_at
    from {{ ref('stg_events') }}
    group by distinct_id
)

select
    v.distinct_id,
    v.first_seen_at,
    v.first_seen_at::date as first_seen_date,
    v.channel,
    v.landing_slug,
    v.client_events_missing,
    coalesce(s.viewed_article, false) as viewed_article,
    coalesce(s.saw_demo, false) as saw_demo,
    coalesce(s.interacted, false) as interacted,
    coalesce(s.requested_run, false) as requested_run,
    v.successful_runs > 0 as activated,
    v.first_success_at as activated_at,
    v.runs,
    v.successful_runs,
    coalesce(s.read_article, false) as read_article,
    coalesce(s.copied_code, false) as copied_code,
    coalesce(s.clicked_repo, false) as clicked_repo,
    coalesce(s.shared_article, false) as shared_article,
    s.first_impression_at
from {{ ref('int_visitors') }} as v
left join steps as s on s.distinct_id = v.distinct_id
