-- Activation by acquisition channel (first touch), among visitors who saw a demo.
select
    channel,
    count(*) as visitors,
    count(*) filter (where saw_demo) as saw_demo,
    count(*) filter (where saw_demo and activated) as activated_after_demo,
    round(
        (count(*) filter (where saw_demo and activated))::numeric
        / nullif(count(*) filter (where saw_demo), 0),
        4
    ) as activation_rate
from {{ ref('fct_visitor_funnel') }}
where not client_events_missing
group by channel
