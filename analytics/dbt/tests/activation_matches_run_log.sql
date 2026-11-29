-- activated must agree with the service's run log.
select f.distinct_id
from {{ ref('fct_visitor_funnel') }} as f
left join (
    select distinct_id, count(*) filter (where status = 'succeeded') as ok
    from {{ ref('stg_demo_runs') }}
    group by distinct_id
) as r using (distinct_id)
where f.activated <> (coalesce(r.ok, 0) > 0)
