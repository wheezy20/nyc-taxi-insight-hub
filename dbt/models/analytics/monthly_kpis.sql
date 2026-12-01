-- Reference implementation of the governed metrics at month grain (Q6.4 consistency check:
-- Superset and the AI assistant must reproduce these numbers).
select
    pickup_month,
    SUM(CASE WHEN is_valid_trip THEN sample_weight ELSE 0 END)                                   as trips,
    SUM(CASE WHEN is_valid_trip THEN total_amount * sample_weight ELSE 0 END)                    as total_revenue,
    AVG(CASE WHEN is_valid_trip THEN fare_amount END)                                            as avg_fare,
    SUM(CASE WHEN is_valid_trip AND payment_type_name = 'Credit card' THEN tip_amount END)
      / NULLIF(SUM(CASE WHEN is_valid_trip AND payment_type_name = 'Credit card' THEN fare_amount END), 0) as tip_rate,
    SUM(CASE WHEN is_valid_trip AND is_airport_trip THEN sample_weight ELSE 0 END)               as airport_trips,
    SUM(CASE WHEN is_valid_trip THEN cbd_congestion_fee * sample_weight ELSE 0 END)              as congestion_fee_revenue,
    SUM(CASE WHEN is_valid_trip THEN sample_weight ELSE 0 END) / NULLIF(SUM(sample_weight), 0)   as valid_trip_rate
from {{ ref('trips') }}
group by 1
