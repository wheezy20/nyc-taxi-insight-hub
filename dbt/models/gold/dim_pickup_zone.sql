{{ config(materialized='view') }}
select zone_key as pickup_zone_key, zone_name as pickup_zone, borough as pickup_borough,
       service_zone as pickup_service_zone, is_airport as pickup_is_airport, area_group as pickup_area_group
from {{ ref('dim_zone') }}
