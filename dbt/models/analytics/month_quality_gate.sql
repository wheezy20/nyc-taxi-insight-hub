-- Month quality gate (Dashboard 5): unexpected batch row-count changes and the decision-pause rule.
--   * row_count_alert: loaded (bronze) rows per day moved more than 25% vs the prior source month
--     (per day, so February's shorter month is not flagged; 25% mirrors the volume_vs_prior_pct signal)
--   * pause rule: pause fare-policy and zone-performance decisions for a month if its governed
--     valid_trip_rate < 90%, its row counts do not reconcile bronze -> silver -> gold, or it has
--     a row-count alert, until an analyst reviews it.
with r as (
    select source_month, bronze_rows, gold_rows, invalid_pct, row_counts_reconcile,
           extract(day from (source_month + interval '1 month - 1 day'))::int as days_in_month
    from {{ ref('reconciliation_bronze_silver') }}
),
vtr as (
    select source_month, {{ governed_metric('valid_trip_rate') }} as valid_trip_rate
    from {{ ref('trips') }} group by 1
),
j as (
    select r.*, vtr.valid_trip_rate,
           round(bronze_rows::numeric / days_in_month, 1)                     as bronze_rows_per_day,
           lag(round(bronze_rows::numeric / days_in_month, 1)) over (order by r.source_month) as prior_rows_per_day
    from r left join vtr using (source_month)
)
select
    source_month,
    bronze_rows,
    days_in_month,
    bronze_rows_per_day,
    prior_rows_per_day,
    round(100.0 * {{ safe_divide('bronze_rows_per_day - prior_rows_per_day', 'prior_rows_per_day') }}, 1) as rows_per_day_change_pct,
    coalesce(abs({{ safe_divide('bronze_rows_per_day - prior_rows_per_day', 'prior_rows_per_day') }}) > 0.25, false) as row_count_alert,
    round(valid_trip_rate::numeric, 4)                                         as valid_trip_rate,
    0.90                                                                       as valid_trip_rate_threshold,
    row_counts_reconcile,
    case
        when valid_trip_rate < 0.90 then 'PAUSE: valid-trip rate below 90%'
        when not row_counts_reconcile then 'PAUSE: row counts do not reconcile'
        when abs({{ safe_divide('bronze_rows_per_day - prior_rows_per_day', 'prior_rows_per_day') }}) > 0.25
            then 'REVIEW: row count per day changed more than 25%'
        else 'OK: use for decisions'
    end                                                                        as decision
from j
