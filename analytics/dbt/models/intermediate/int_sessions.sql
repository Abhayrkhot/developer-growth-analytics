-- Client events grouped into sessions: a gap longer than session_gap_minutes starts a new one.
with ordered as (
    select
        distinct_id,
        ts,
        event,
        lag(ts) over (partition by distinct_id order by ts) as prev_ts
    from {{ ref('stg_events') }}
),

flagged as (
    select
        *,
        case
            when prev_ts is null
                or ts - prev_ts > interval '{{ var("session_gap_minutes") }} minutes' then 1
            else 0
        end as is_new
    from ordered
),

numbered as (
    select
        *,
        sum(is_new) over (partition by distinct_id order by ts rows unbounded preceding)
            as session_number
    from flagged
)

select
    distinct_id,
    session_number,
    min(ts) as started_at,
    max(ts) as ended_at,
    count(*) as events,
    count(*) filter (where event = 'article_viewed') as articles_viewed
from numbered
group by distinct_id, session_number
