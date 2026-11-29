{{ config(severity='warn', warn_if='>0') }}
-- More than 1% of plan events failing validation means a client is sending bad data.
with counts as (
    select
        (select count(*) from {{ source('raw', 'quarantine') }}) as bad,
        (select count(*) from {{ source('raw', 'events') }}) as good
)
select * from counts where bad > 0.01 * greatest(good + bad, 1)
