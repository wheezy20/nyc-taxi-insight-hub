select
    locationid::int  as location_id,
    borough,
    zone             as zone_name,
    service_zone
from {{ source('bronze', 'taxi_zone_lookup') }}
