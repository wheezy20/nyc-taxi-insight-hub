# Medallion data quality (Q3)

## Policy: retain and flag, never silently delete

Every bronze record reaches silver and gold. Each one gets a `quality_status`:

* **invalid**: a hard defect that makes the trip's money or time untrustworthy. Kept in silver and gold, **excluded from every approved metric** (`is_valid_trip = false`).
* **suspicious**: a soft defect where the trip probably happened but an attribute is unknown. Kept **and included** in metrics, visible on Dashboard 5.
* **valid**: no defects.

**Why this policy rather than quarantine or deletion:** deleting rows makes totals drift with no explanation, and a separate quarantine table makes reconciliation harder. Retaining with flags means bronze, silver and gold always have the same row count (a dbt test enforces it), every exclusion has a recorded reason, and a rule can be changed later with a full refresh without re-ingesting anything.

## Rules (silver, `dbt/models/silver/slv_trips.sql`)

| Rule | Condition | Status | Rationale |
|---|---|---|---|
| Explicit types | timestamps `timestamp`, money `numeric(12,2)` via `money()`, codes `int` | n/a | Consistent arithmetic and joins |
| pickup_after_dropoff | dropoff_at <= pickup_at | invalid | Duration impossible |
| negative_amount | any fare/fee/tip/total < 0 | invalid | Refunds and voids are not revenue events |
| duplicate | same vendor, pickup, dropoff, zones, distance and total within a source month; first row (lowest source_row_id) kept | invalid (later copies) | Double-submitted records inflate volume |
| out_of_period | pickup month differs from the file's month | invalid | Clock errors (e.g. 2009 timestamps) |
| unrealistic_duration | duration > 180 minutes | invalid | Meter left running |
| implausible_distance | distance > 100 miles | invalid | Odometer/GPS fault |
| implausible_speed | distance / duration > 80 mph | invalid | Physically implausible in NYC |
| unknown_zone | pickup or dropoff zone null, 264 (Unknown) or 265 (Outside NYC) | suspicious | Trip real, location unknown |
| zero_distance | distance <= 0 | suspicious | Can be legitimate (flat fares, short cancels) |
| unknown_payment | payment_type outside 0 to 6 | suspicious | Mapped to "Unknown" in gold |
| unknown_rate_code | rate code null or not 1 to 6 (99 = unknown) | suspicious | Mapped to "Unknown" in gold |

`primary_issue` records the first hard defect found, otherwise the first soft one, so each record is counted once in exclusion reports.

## Reconciliation evidence

Built as `analytics.reconciliation_bronze_silver` and checked by the dbt test `assert_no_rows_lost_bronze_to_gold`.

```sql
select * from analytics.reconciliation_bronze_silver order by 1;
select source_month, quality_status, primary_issue, sum(records)
from analytics.quality_summary group by 1, 2, 3 order by 1, 2, 4 desc;
```

### Results on the loaded data (10% sample, Oct 2024 to Mar 2025, run of 1 Dec 2026)

| Month | Bronze | Silver | Gold | Valid | Suspicious | Invalid | Invalid % | Bronze total $ | Silver total $ | Approved total $ | Excluded $ | Reconciles |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2024-10 | 383,378 | 383,378 | 383,378 | 326,292 | 49,126 | 7,960 | 2.08 | 10,913,849.41 | 10,913,849.41 | 11,069,793.47 | -155,944.06 | true |
| 2024-11 | 364,637 | 364,637 | 364,637 | 310,354 | 46,665 | 7,618 | 2.09 | 10,053,585.59 | 10,053,585.59 | 10,197,273.05 | -143,687.46 | true |
| 2024-12 | 366,838 | 366,838 | 366,838 | 315,961 | 42,525 | 8,352 | 2.28 | 10,390,508.55 | 10,390,508.55 | 10,568,269.69 | -177,761.14 | true |
| 2025-01 | 347,523 | 347,523 | 347,523 | 277,197 | 55,116 | 15,210 | 4.38 | 8,821,892.60 | 8,821,892.60 | 8,940,938.49 | -119,045.89 | true |
| 2025-02 | 357,755 | 357,755 | 357,755 | 261,711 | 76,950 | 19,094 | 5.34 | 8,948,982.37 | 8,948,982.37 | 9,018,420.49 | -69,438.12 | true |
| 2025-03 | 414,526 | 414,526 | 414,526 | 303,563 | 87,727 | 23,236 | 5.61 | 10,899,388.95 | 10,899,388.95 | 10,961,597.65 | -62,208.70 | true |

(Sampled amounts; multiply by `sample_weight` = 10 for full-volume estimates.)

**Rows:** bronze = silver = gold in every month, so nothing was silently dropped. **Money:** bronze and silver totals match to the cent. Approved totals are *higher* than silver totals because the excluded records net to a **negative** amount: they are dominated by refunds and voids.

### Exclusions by reason (invalid, sampled records)

| Reason | Oct | Nov | Dec | Jan | Feb | Mar | Explanation |
|---|---|---|---|---|---|---|---|
| negative_amount | 7,547 | 7,102 | 7,869 | 14,772 | 18,335 | 20,803 | Refunds, voids and disputes. They reverse revenue rather than represent trips. **Nearly tripled from Jan 2025**, coinciding with congestion pricing (5 Jan 2025): likely more fee reversals and adjustments. Needs confirmation from TLC before any conclusion. |
| pickup_after_dropoff | 113 | 198 | 137 | 214 | 531 | **2,194** | Impossible durations. The **tenfold jump in March 2025** is a vendor feed anomaly worth raising with TLC; it is the strongest single data-quality signal in the window. |
| unrealistic_duration (>180 min) | 195 | 214 | 211 | 132 | 140 | 141 | Meters left running. |
| implausible_speed (>80 mph) | 88 | 84 | 115 | 80 | 63 | 82 | GPS/odometer faults. |
| implausible_distance (>100 mi) | 13 | 13 | 14 | 11 | 20 | 13 | Odometer faults. |
| out_of_period | 4 | 7 | 6 | 1 | 5 | 3 | Vendor clock errors (pickup outside the file month). |
| duplicate | 0 | 0 | 0 | 0 | 0 | 0 | No exact duplicates found by the rule. |

### Suspicious records (kept in metrics, monitored)

| Reason | Oct | Mar | Note |
|---|---|---|---|
| unknown_rate_code | 38,037 (9.9%) | 76,578 (18.5%) | Rate code null or 99. **Doubled over the window**, so rate-code analysis (Dashboard 4) is less reliable for 2025 months; flagged on the dashboard. |
| zero_distance | 7,092 | 8,531 | Flat fares and very short trips; legitimate but excluded from revenue-per-mile. |
| unknown_zone (264/265) | 3,997 | 2,618 | Location unknown or outside NYC; trips are real. |

**Governance reading:** every month stays above the 90% valid threshold (worst: March 2025, 94.4% valid), so no month triggers the decision-pause rule. The trend from 2.1% to 5.6% invalid, plus the rate-code and pickup-after-dropoff jumps, is reported on Dashboard 5 as something to investigate with the data provider.
