-- The demo service's own record of every run: the source of truth for activation.
select
    run_id,
    session_id,
    distinct_id,
    demo,
    input_kind,
    status,
    error_kind,
    latency_ms,
    queue_ms,
    batch_size,
    cache_hit,
    service_version,
    created_at
from {{ source('app', 'demo_runs') }}
