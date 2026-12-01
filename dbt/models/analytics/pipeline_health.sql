-- Operational signals per pipeline run, published for the Service Efficiency / DQ dashboard.
select run_id, signal, value, threshold, status, detail, recorded_at
from {{ source('ops', 'pipeline_run_signals') }}
