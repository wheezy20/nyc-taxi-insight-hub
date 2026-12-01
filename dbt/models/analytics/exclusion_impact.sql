-- Exclusion impact (Dashboard 1): headline metrics before and after quality exclusions, per source
-- month (file month, so records with out-of-period pickup dates still count in their batch).
--   all_records      : every loaded record, no quality filter (what a naive sum would report)
--   governed         : the governed metric (excludes invalid, keeps suspicious) = what dashboards show
--   valid_only       : also excludes suspicious records (sensitivity check)
-- The governed columns use the catalogue formulas via governed_metric; the other two apply the
-- same expressions with a different record filter, written out here and labelled as non-governed.
select
    source_month,
    round(sum(sample_weight)::numeric, 0)                                                   as trips_all_records,
    round({{ governed_metric('trips') }}::numeric, 0)                                       as trips_governed,
    round(sum(case when quality_status = 'valid' then sample_weight else 0 end)::numeric, 0) as trips_valid_only,
    round(sum(total_amount * sample_weight)::numeric, 2)                                    as revenue_all_records,
    round({{ governed_metric('total_revenue') }}::numeric, 2)                               as revenue_governed,
    round(sum(case when quality_status = 'valid' then total_amount * sample_weight else 0 end)::numeric, 2) as revenue_valid_only,
    round(avg(fare_amount)::numeric, 2)                                                     as avg_fare_all_records,
    round({{ governed_metric('avg_fare') }}::numeric, 2)                                    as avg_fare_governed,
    round(avg(case when quality_status = 'valid' then fare_amount end)::numeric, 2)         as avg_fare_valid_only,
    -- % change in revenue from applying the governed exclusions. Positive means the excluded invalid
    -- records net to negative money (refunds, voids, negative-amount errors).
    round(100.0 * ({{ safe_divide(governed_metric('total_revenue'), 'sum(total_amount * sample_weight)') }} - 1), 2) as revenue_effect_of_exclusions_pct
from {{ ref('trips') }}
group by 1
