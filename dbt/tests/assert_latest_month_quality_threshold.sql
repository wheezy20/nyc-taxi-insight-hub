-- Governance gate: warn (do not fail) if the valid-trip rate of any month drops below 90%.
{{ config(severity='warn') }}
select source_month, 1 - invalid_pct / 100.0 as valid_rate
from {{ ref('reconciliation_bronze_silver') }} where invalid_pct > 10
