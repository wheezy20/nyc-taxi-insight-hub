-- Data-quality status by source month (Dashboard 5 and the AI's quality caveats).
select
    source_month,
    quality_status,
    coalesce(primary_issue, 'none') as primary_issue,
    count(*)                        as records,
    sum(sample_weight)              as estimated_records,
    sum(total_amount)               as total_amount_sampled
from {{ ref('trips') }}
group by 1, 2, 3
