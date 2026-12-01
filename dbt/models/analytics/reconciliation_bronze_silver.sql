-- Q3 evidence: bronze -> silver -> gold row counts and money totals per source month.
-- Silver/gold must equal bronze (nothing silently dropped); exclusions are explained by status.
with b as (
    select _source_month as source_month, count(*) as bronze_rows, round(sum(total_amount)::numeric, 2) as bronze_total_amount
    from {{ source('bronze', 'yellow_trips') }} group by 1
),
s as (
    select source_month, count(*) as silver_rows, sum(total_amount) as silver_total_amount
    from {{ ref('slv_trips') }} group by 1
),
g as (
    select source_month,
           count(*)                                         as gold_rows,
           count(*) filter (where quality_status = 'valid')      as valid_rows,
           count(*) filter (where quality_status = 'suspicious') as suspicious_rows,
           count(*) filter (where quality_status = 'invalid')    as invalid_rows,
           sum(total_amount) filter (where is_valid_trip)        as approved_total_amount
    from {{ ref('fct_trip') }} group by 1
)
select
    b.source_month,
    b.bronze_rows, s.silver_rows, g.gold_rows,
    g.valid_rows, g.suspicious_rows, g.invalid_rows,
    round(100.0 * g.invalid_rows / nullif(g.gold_rows, 0), 2)  as invalid_pct,
    b.bronze_total_amount, s.silver_total_amount, g.approved_total_amount,
    s.silver_total_amount - g.approved_total_amount             as amount_excluded_from_metrics,
    (b.bronze_rows = s.silver_rows and s.silver_rows = g.gold_rows) as row_counts_reconcile
from b
left join s using (source_month)
left join g using (source_month)
