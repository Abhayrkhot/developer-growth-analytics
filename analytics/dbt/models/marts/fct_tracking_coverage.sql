-- How much the browser collector misses, measured against the service's own run log:
-- runs the service served whose demo_run_requested event never arrived.
select
    count(*) as server_runs,
    count(c.run_id) as runs_with_client_event,
    round(1 - count(c.run_id)::numeric / nullif(count(*), 0), 4) as client_loss_rate,
    count(distinct r.distinct_id) as server_visitors,
    count(distinct r.distinct_id) filter (where c.run_id is null) as visitors_missing_client_events
from {{ ref('stg_demo_runs') }} as r
left join (
    select distinct run_id from {{ ref('stg_events') }} where event = 'demo_run_requested'
) as c on c.run_id = r.run_id
