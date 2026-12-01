{{ config(materialized='table') }}
-- Grain: clock hour of pickup. Service periods support capacity planning (Dashboard 2).
select
    h                                       as time_key,
    lpad(h::text, 2, '0') || ':00'          as hour_label,
    case when h between 0 and 5   then 'Late night'
         when h between 6 and 9   then 'AM peak'
         when h between 10 and 15 then 'Midday'
         when h between 16 and 19 then 'PM peak'
         else 'Evening' end                  as day_part,
    h between 6 and 9 or h between 16 and 19 as is_peak
from generate_series(0, 23) h
