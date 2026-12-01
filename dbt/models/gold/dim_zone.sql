{{ config(materialized='table', indexes=[{'columns': ['zone_key'], 'unique': True}]) }}
-- Conformed zone dimension; dim_pickup_zone / dim_dropoff_zone are role-playing views of it.
select
    location_id                                                   as zone_key,
    zone_name,
    borough,
    service_zone,
    location_id in ({{ var('airport_zone_ids') | join(', ') }})   as is_airport,
    case when location_id in ({{ var('airport_zone_ids') | join(', ') }}) then 'Airport'
         when borough = 'Manhattan' and service_zone = 'Yellow Zone' then 'Manhattan core'
         when borough in ('Unknown', 'N/A') or location_id in (264, 265) then 'Unknown'
         else 'Outer borough' end                                 as area_group
from {{ ref('stg_taxi_zones') }}
