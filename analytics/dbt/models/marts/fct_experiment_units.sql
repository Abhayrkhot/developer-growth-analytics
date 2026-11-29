-- One row per (experiment, visitor) from the visitor's first exposure: the unit of analysis.
-- outcome_activated: a demo run succeeded within activation_window_hours after first exposure.
with exposures as (
    select
        experiment,
        distinct_id,
        min(ts) as first_exposed_at,
        (array_agg(variant order by ts))[1] as variant,
        count(distinct variant) as variants_seen,
        count(*) as exposures
    from {{ ref('stg_events') }}
    where event = 'experiment_exposed'
    group by experiment, distinct_id
),

outcomes as (
    select
        e.experiment,
        e.distinct_id,
        count(r.run_id) filter (where r.status = 'succeeded') as successful_runs,
        min(r.created_at) filter (where r.status = 'succeeded') as first_success_at,
        count(r.run_id) as runs
    from exposures as e
    left join {{ ref('stg_demo_runs') }} as r
        on r.distinct_id = e.distinct_id
        and r.created_at >= e.first_exposed_at
        and r.created_at < e.first_exposed_at
            + interval '{{ var("activation_window_hours") }} hours'
    group by e.experiment, e.distinct_id
),

pre as (
    -- Covariates fixed before exposure, for variance reduction and segment checks.
    select
        e.experiment,
        e.distinct_id,
        count(*) filter (where ev.ts < e.first_exposed_at - interval '30 minutes') > 0
            as returning_visitor
    from exposures as e
    join {{ ref('stg_events') }} as ev on ev.distinct_id = e.distinct_id
    group by e.experiment, e.distinct_id
)

select
    e.experiment,
    e.distinct_id,
    e.variant,
    e.variants_seen,
    e.exposures,
    e.first_exposed_at,
    v.channel,
    v.landing_slug,
    coalesce(p.returning_visitor, false) as returning_visitor,
    o.successful_runs > 0 as outcome_activated,
    o.successful_runs as outcome_successful_runs,
    o.runs as outcome_runs,
    o.first_success_at
from exposures as e
join outcomes as o using (experiment, distinct_id)
left join pre as p using (experiment, distinct_id)
left join {{ ref('int_visitors') }} as v on v.distinct_id = e.distinct_id
