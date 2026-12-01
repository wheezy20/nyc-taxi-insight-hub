{{ config(materialized='table', indexes=[{'columns': ['date_key'], 'unique': True}]) }}
-- Wide spine (2000-2030) so out-of-period source records still join; holidays from seed.
with days as (
    select d::date as full_date from generate_series('2000-01-01'::date, '2030-12-31'::date, interval '1 day') d
)
select
    to_char(full_date, 'YYYYMMDD')::int          as date_key,
    full_date,
    extract(year from full_date)::int             as year,
    extract(quarter from full_date)::int          as quarter,
    extract(month from full_date)::int            as month,
    to_char(full_date, 'Mon YYYY')                as month_label,
    date_trunc('month', full_date)::date          as month_start,
    date_trunc('week', full_date)::date           as week_start,
    extract(isodow from full_date)::int           as day_of_week,
    trim(to_char(full_date, 'Day'))               as day_name,
    extract(isodow from full_date) in (6, 7)      as is_weekend,
    h.holiday_date is not null                    as is_holiday,
    h.holiday_name,
    case when h.holiday_date is not null then 'Holiday'
         when extract(isodow from full_date) in (6, 7) then 'Weekend'
         else 'Weekday' end                        as day_type
from days
left join {{ ref('us_holidays') }} h on h.holiday_date = days.full_date
