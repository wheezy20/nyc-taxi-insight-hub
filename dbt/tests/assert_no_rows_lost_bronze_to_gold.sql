-- Fails if any source month has a different row count in bronze, silver and gold.
select * from {{ ref('reconciliation_bronze_silver') }} where not row_counts_reconcile
