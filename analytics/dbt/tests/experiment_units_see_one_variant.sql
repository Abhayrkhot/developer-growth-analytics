-- Assignment is deterministic, so a visitor exposed under two arms means a bug in assignment or
-- exposure logging. The analysis also recomputes arms offline and reports any mismatch.
select experiment, distinct_id, variants_seen
from {{ ref('fct_experiment_units') }}
where variants_seen > 1
