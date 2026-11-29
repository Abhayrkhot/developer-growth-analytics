-- Each visitor is one unit per experiment.
select experiment, distinct_id, count(*) as n
from {{ ref('fct_experiment_units') }}
group by experiment, distinct_id
having count(*) > 1
