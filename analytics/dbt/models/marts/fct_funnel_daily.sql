-- Visitors reaching each step, by the day they were first seen. Steps before activation need
-- browser events, so they cover only visitors whose analytics loaded; activation covers everyone.
select
    first_seen_date,
    count(*) as visitors,
    count(*) filter (where not client_events_missing) as tracked_visitors,
    count(*) filter (where viewed_article) as viewed_article,
    count(*) filter (where saw_demo) as saw_demo,
    count(*) filter (where interacted) as interacted,
    count(*) filter (where requested_run) as requested_run,
    count(*) filter (where activated) as activated,
    count(*) filter (where activated and client_events_missing) as activated_untracked
from {{ ref('fct_visitor_funnel') }}
group by first_seen_date
