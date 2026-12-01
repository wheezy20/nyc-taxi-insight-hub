select trip_key from {{ ref('fct_trip') }} where is_valid_trip and dropoff_at <= pickup_at
