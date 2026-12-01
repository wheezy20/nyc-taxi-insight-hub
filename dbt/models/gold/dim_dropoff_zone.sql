{{ config(materialized='view') }}
select zone_key as dropoff_zone_key, zone_name as dropoff_zone, borough as dropoff_borough,
       service_zone as dropoff_service_zone, is_airport as dropoff_is_airport, area_group as dropoff_area_group
from {{ ref('dim_zone') }}
