"""
Dashboards as code (Q7, Q13). Idempotent: re-running replaces the six dashboards and their charts.

  docker compose exec superset python /app/setup_superset.py

1. Registers the warehouse with the READ-ONLY superset_reader role (sees the analytics schema only).
2. Registers certified datasets on approved analytics models.
3. Loads every governed metric from analytics.metric_catalogue into the trips dataset, so the
   Superset metric expressions are the catalogue formulas byte for byte (Q6.4 consistency).
4. Builds six dashboards with date/borough filters, cross-filtering, a "last refreshed" table, and a
   written insight + next question computed from the governed metrics at build time.
"""
from __future__ import annotations

import json
import os
import sys
import uuid

sys.path.insert(0, os.path.dirname(__file__))
from superset_api import Superset  # noqa: E402

DB_NAME = "NYC Taxi Warehouse (read-only)"
WINDOW = "2024-10-01 : 2025-04-01"
OWNER = "MetroMove data platform"
D3 = {"USD": "$,.2f", "ratio": ".1%", "trips": ",.0f", "miles": ",.2f", "minutes": ",.1f",
      "USD per mile": "$,.2f", "trips per hour": ",.1f", "kg CO2": ",.0f"}

ss = Superset()


# ---------------------------------------------------------------- 1. database
def ensure_database():
    pw = os.environ.get("SUPERSET_READER_PASSWORD", "change_me_bi")
    host = os.getenv("WAREHOUSE_HOST", "postgres")
    uri = f"postgresql+psycopg2://superset_reader:{pw}@{host}:5432/warehouse"
    db = ss.find_database(DB_NAME)
    body = {"database_name": DB_NAME, "sqlalchemy_uri": uri, "expose_in_sqllab": True,
            "allow_dml": False, "allow_ctas": False, "allow_cvas": False, "allow_run_async": False,
            "extra": json.dumps({"metadata_cache_timeout": {}, "schemas_allowed_for_file_upload": []})}
    if db:
        ss.put(f"/api/v1/database/{db['id']}", body)
        return db["id"]
    return ss.post("/api/v1/database/", body)["id"]


# ---------------------------------------------------------------- 2/3. datasets + metrics
def certification(details):
    return json.dumps({"certification": {"certified_by": OWNER, "details": details}})


def ensure_dataset(db_id, table, description, metrics=None, main_dttm=None):
    ds = ss.find_dataset("analytics", table)
    ds_id = ds["id"] if ds else ss.post("/api/v1/dataset/", {"database": db_id, "schema": "analytics",
                                                             "table_name": table})["id"]
    current = ss.get(f"/api/v1/dataset/{ds_id}")["result"]
    body = {"description": description, "extra": certification(description), "owners": []}
    if main_dttm:
        body["main_dttm_col"] = main_dttm
    if metrics is not None:
        existing = {m["metric_name"]: m["id"] for m in current["metrics"]}
        body["metrics"] = [{**m, "id": existing[m["metric_name"]]} if m["metric_name"] in existing else m
                           for m in metrics]
    ss.put(f"/api/v1/dataset/{ds_id}", body)
    return ds_id


def catalogue_metrics(db_id):
    rows = ss.sql(db_id, "select * from analytics.metric_catalogue order by metric_name")
    out = []
    for r in rows:
        desc = f"{r['description']} | Filters: {r['filters']} | Grains: {r['time_grains']} | Owner: {r['owner']}"
        if str(r["is_proxy"]).lower() == "true":
            desc = "PROXY/ESTIMATE. " + desc
        out.append({"metric_name": r["metric_name"], "verbose_name": r["label"], "expression": r["formula_sql"],
                    "description": desc, "d3format": D3.get(r["unit"], ",.2f"),
                    "extra": json.dumps({"certification": {"certified_by": r["owner"],
                                                           "details": "Governed metric from analytics.metric_catalogue"}})})
    return out, rows


# ---------------------------------------------------------------- chart helpers
def tf(extra=None):
    f = [{"clause": "WHERE", "subject": "pickup_date", "operator": "TEMPORAL_RANGE",
          "comparator": WINDOW, "expressionType": "SIMPLE"}]
    if extra:
        f.append({"clause": "WHERE", "expressionType": "SQL", "sqlExpression": extra})
    return f


def big(metric, sub, fmt=None):
    return {"viz_type": "big_number_total", "metric": metric, "adhoc_filters": tf(), "subheader": sub,
            "y_axis_format": fmt or "SMART_NUMBER", "header_font_size": 0.4, "subheader_font_size": 0.15}


def line(metrics, grain="P1W", groupby=(), extra=None, fmt="SMART_NUMBER"):
    return {"viz_type": "echarts_timeseries_line", "x_axis": "pickup_date", "time_grain_sqla": grain,
            "metrics": list(metrics), "groupby": list(groupby), "adhoc_filters": tf(extra), "row_limit": 10000,
            "show_legend": True, "rich_tooltip": True, "y_axis_format": fmt, "markerEnabled": True}


def bar(x, metrics, groupby=(), grain=None, stack=None, extra=None, fmt="SMART_NUMBER", limit=10000, horizontal=False):
    fd = {"viz_type": "echarts_timeseries_bar", "x_axis": x, "metrics": list(metrics), "groupby": list(groupby),
          "adhoc_filters": tf(extra), "row_limit": limit, "show_legend": True, "rich_tooltip": True,
          "y_axis_format": fmt, "stack": stack, "orientation": "horizontal" if horizontal else "vertical",
          "x_axis_sort_asc": True}
    if grain:
        fd["time_grain_sqla"] = grain
    return fd


def table(groupby, metrics, sort, limit=20, extra=None, asc=False, having=None):
    filters = tf(extra)
    if having:
        filters.append({"clause": "HAVING", "expressionType": "SQL", "sqlExpression": having})
    return {"viz_type": "table", "query_mode": "aggregate", "groupby": list(groupby), "metrics": list(metrics),
            "all_columns": [], "timeseries_limit_metric": sort, "order_desc": not asc, "row_limit": limit,
            "adhoc_filters": filters, "table_timestamp_format": "%Y-%m-%d", "show_cell_bars": True}


def raw(cols, limit=100, filters=None):
    return {"viz_type": "table", "query_mode": "raw", "all_columns": list(cols), "row_limit": limit,
            "adhoc_filters": filters or [], "table_timestamp_format": "%Y-%m-%d %H:%M"}


def heat(x, y, metric, extra=None):
    return {"viz_type": "heatmap_v2", "x_axis": x, "groupby": y, "metric": metric, "adhoc_filters": tf(extra),
            "normalize_across": "heatmap", "linear_color_scheme": "blue_white_yellow", "row_limit": 10000,
            "sort_x_axis": "alpha_asc", "sort_y_axis": "alpha_asc", "show_legend": True, "show_values": False}


def hourly(metric, groupby, extra=None, fmt="SMART_NUMBER"):
    """Hour-of-day profile, one line per group. Replaces heatmap_v2, which rendered empty (NaN) in 4.1.1."""
    return {"viz_type": "echarts_timeseries_line", "x_axis": "pickup_hour", "metrics": [metric],
            "groupby": [groupby], "adhoc_filters": tf(extra), "row_limit": 10000, "show_legend": True,
            "rich_tooltip": True, "y_axis_format": fmt, "markerEnabled": True, "x_axis_sort_asc": True}


def pie(groupby, metric, extra=None):
    return {"viz_type": "pie", "groupby": [groupby], "metric": metric, "adhoc_filters": tf(extra),
            "show_labels": True, "label_type": "key_percent", "donut": True, "show_legend": True, "row_limit": 100}


# ---------------------------------------------------------------- 4. insights from governed metrics
def q(db_id, sql):
    return ss.sql(db_id, sql)


def M(rows, name):
    return next(r["formula_sql"] for r in rows if r["metric_name"] == name)


def insights(db_id, cat):
    W = "pickup_date >= '2024-10-01' and pickup_date < '2025-04-01'"
    mo = q(db_id, f"""select pickup_month, {M(cat,'trips')} as trips, {M(cat,'total_revenue')} as rev,
                      {M(cat,'avg_fare')} as fare, {M(cat,'valid_trip_rate')} as vtr,
                      {M(cat,'avg_distance')} as dist
                      from analytics.trips where {W} group by 1 order by 1""")
    first, last, prev = mo[0], mo[-1], mo[-2]
    pct = lambda a, b: 100.0 * (a - b) / b if b else 0.0
    boro = q(db_id, f"""select pickup_borough, {M(cat,'trips')} as trips from analytics.trips
                        where {W} group by 1 order by 2 desc""")
    tot = sum(r["trips"] for r in boro) or 1
    peak = q(db_id, f"""select day_type, pickup_hour, {M(cat,'trips')} as trips from analytics.trips where {W}
                        group by 1,2 order by 3 desc limit 1""")[0]
    weekend_peak = q(db_id, f"""select pickup_hour, {M(cat,'trips')} as trips from analytics.trips where {W}
                        and day_type = 'Weekend' group by 1 order by 2 desc limit 1""")[0]
    route = q(db_id, f"""select route, {M(cat,'trips')} as trips from analytics.trips where {W}
                        and pickup_zone <> dropoff_zone group by 1 order by 2 desc limit 1""")[0]
    tip = q(db_id, f"""select fare_band, {M(cat,'tip_rate')} as tr from analytics.trips where {W}
                       group by 1 order by 1""")
    cash = q(db_id, f"""select 100.0 * sum(case when is_valid_trip and payment_type_name='Cash' then sample_weight else 0 end)
                        / nullif(sum(case when is_valid_trip then sample_weight else 0 end),0) as cash_pct
                        from analytics.trips where {W}""")[0]
    cbd = q(db_id, f"""select {M(cat,'congestion_fee_revenue')} as cbd, {M(cat,'total_revenue')} as rev
                       from analytics.trips where pickup_date >= '2025-01-05' and pickup_date < '2025-04-01'""")[0]
    dq = q(db_id, """select primary_issue, sum(records) as n from analytics.quality_summary
                     where quality_status = 'invalid' group by 1 order by 2 desc limit 3""")
    worst = q(db_id, """select source_month, invalid_pct from analytics.reconciliation_bronze_silver
                        order by invalid_pct desc limit 1""")[0]
    air = q(db_id, f"""select {M(cat,'airport_trips')} as a, {M(cat,'trips')} as t from analytics.trips where {W}""")[0]
    co2 = q(db_id, f"""select pickup_borough, {M(cat,'est_co2_kg')} as kg from analytics.trips where {W}
                       group by 1 order by 2 desc limit 1""")[0]
    f = lambda x: f"{x:,.0f}"
    tip_txt = ", ".join(f"{r['fare_band'][3:]}: {100*(r['tr'] or 0):.1f}%" for r in tip)
    dq_txt = ", ".join(f"{r['primary_issue'].replace('_',' ')} ({f(r['n'])} sampled records)" for r in dq)
    return {
        "exec": (f"Valid trips moved from **{f(first['trips'])}** in {str(first['pickup_month'])[:7]} to **{f(last['trips'])}** "
                 f"in {str(last['pickup_month'])[:7]} ({pct(last['trips'], prev['trips']):+.1f}% vs the prior month). "
                 f"Revenue changed {pct(last['rev'], prev['rev']):+.1f}% month on month while average fare moved "
                 f"{pct(last['fare'], prev['fare']):+.1f}% and average distance {pct(last['dist'], prev['dist']):+.1f}%, so revenue "
                 f"tracks volume more than price. Valid-trip rate in the latest month is **{100*last['vtr']:.1f}%**; all figures "
                 f"exclude invalid records. Manhattan carries **{100*next((r['trips'] for r in boro if r['pickup_borough']=='Manhattan'),0)/tot:.0f}%** of trips.",
                 "Which Manhattan zones explain most of the latest month-on-month change?"),
        "demand": (f"The single busiest slot is **{peak['day_type'].lower()} {peak['pickup_hour']:02d}:00** "
                   f"(~{f(peak['trips'])} trips over the window); weekend demand peaks at **{weekend_peak['pickup_hour']:02d}:00**, "
                   f"so weekend capacity should shift later in the day than weekday capacity.",
                   "Do airport trips peak at different hours from city trips enough to justify separate staffing?"),
        "geo": (f"The busiest zone-to-zone route is **{route['route']}** (~{f(route['trips'])} trips). Demand is highly "
                f"concentrated: Manhattan pickups dominate, and outer-borough zones show low volume, which is a demand "
                f"proxy only (yellow cabs are hailed mostly in Manhattan; green taxis and FHVs serve outer boroughs).",
                "Which high-revenue, low-volume routes could support targeted airport or event services?"),
        "fare": (f"Card tip rate by fare band: {tip_txt}. Cash is **{cash['cash_pct']:.1f}%** of valid trips and its tips "
                 f"are never recorded, so observed tipping understates reality. Since 5 Jan 2025 the CBD congestion fee "
                 f"added **${f(cbd['cbd'])}** (est.), about **{100*(cbd['cbd'] or 0)/(cbd['rev'] or 1):.1f}%** of revenue.",
                 "Is the congestion fee changing trip lengths or payment mix for trips into the charging zone?"),
        "quality": (f"Top reasons records are excluded: {dq_txt}. The worst month is **{str(worst['source_month'])[:7]}** "
                    f"with **{worst['invalid_pct']}%** invalid. Decision rule: if any month's valid-trip rate drops below "
                    f"**90%**, pause fare-policy and zone-performance decisions for that month until reviewed.",
                    "Are invalid records concentrated in one vendor, pointing to a meter or feed fault?"),
        "city": (f"Airport-related trips are **{100*air['a']/(air['t'] or 1):.1f}%** of valid trips. Highest estimated "
                 f"distance-based emissions come from **{co2['pickup_borough']}** pickups (~{f(co2['kg'])} kg CO2, ESTIMATE: "
                 f"0.40 kg per mile, ignores vehicle type and empty miles). **Top actions for next month:** "
                 f"(1) align weekend capacity to the later peak, validate with trips per active hour by hour; "
                 f"(2) review data feeds for the top invalid-record cause before using that month for policy; "
                 f"(3) monitor congestion-fee revenue by zone to test whether trip patterns shift.",
                 "What external data (wait times, FHV supply, events) is needed before calling any zone underserved?"),
    }


# ---------------------------------------------------------------- 5. dashboards
def layout(items):
    """items: list of rows; each row is a list of (kind, id_or_text, width, height)."""
    pos = {"DASHBOARD_VERSION_KEY": "v2",
           "ROOT_ID": {"type": "ROOT", "id": "ROOT_ID", "children": ["GRID_ID"]},
           "GRID_ID": {"type": "GRID", "id": "GRID_ID", "children": [], "parents": ["ROOT_ID"]}}
    for r_i, row in enumerate(items):
        rid = f"ROW-{r_i}"
        pos["GRID_ID"]["children"].append(rid)
        pos[rid] = {"type": "ROW", "id": rid, "children": [], "parents": ["ROOT_ID", "GRID_ID"],
                    "meta": {"background": "BACKGROUND_TRANSPARENT"}}
        for c_i, (kind, val, w, h) in enumerate(row):
            cid = f"{kind.upper()}-{r_i}-{c_i}"
            pos[rid]["children"].append(cid)
            meta = {"width": w, "height": h}
            if kind == "chart":
                meta.update(chartId=val[0], sliceName=val[1], uuid=str(uuid.uuid4()))
            else:
                meta["code"] = val
            pos[cid] = {"type": kind.upper(), "id": cid, "children": [], "parents": ["ROOT_ID", "GRID_ID", rid],
                        "meta": meta}
    return pos


def native_filters(trips_id, chart_ids):
    def flt(name, ftype, col=None):
        f = {"id": f"NATIVE_FILTER-{uuid.uuid4().hex[:10]}", "name": name, "filterType": ftype,
             "type": "NATIVE_FILTER", "cascadeParentIds": [], "description": "",
             "scope": {"rootPath": ["ROOT_ID"], "excluded": []}, "chartsInScope": chart_ids,
             "controlValues": {"enableEmptyFilter": False, "multiSelect": True, "searchAllOptions": False,
                               "inverseSelection": False, "defaultToFirstItem": False},
             "defaultDataMask": {"filterState": {}, "extraFormData": {}}, "targets": [{}]}
        if col:
            f["targets"] = [{"datasetId": trips_id, "column": {"name": col}}]
        return f
    return [flt("Date range", "filter_time"), flt("Pickup borough", "filter_select", "pickup_borough"),
            flt("Day type", "filter_select", "day_type"), flt("Payment type", "filter_select", "payment_type_name")]


def build_dashboard(title, slug, question, insight, next_q, chart_rows, ids, metrics_used):
    old = ss.find_dashboard(slug)
    if old:
        for c in ss.get(f"/api/v1/dashboard/{old['id']}/charts")["result"]:
            ss.delete(f"/api/v1/chart/{c['id']}")
        ss.delete(f"/api/v1/dashboard/{old['id']}")
    dash_id = ss.post("/api/v1/dashboard/", {"dashboard_title": title, "slug": slug, "published": True})["id"]

    header = (f"### {question}\n"
              f"Governed metrics: `{'`, `'.join(metrics_used)}` (definitions: **analytics.metric_catalogue**). "
              f"Valid trips only unless stated; volumes are scaled from a 10% systematic sample (sample_weight).")
    footer = (f"#### So what?\n{insight}\n\n**Recommended next question:** {next_q}\n\n"
              f"<small>Insight text generated from governed metrics when this dashboard was built; "
              f"an analyst should review it before circulation.</small>")
    rows, chart_ids = [[("markdown", header, 12, 18)]], []
    for row in chart_rows:
        built = []
        for name, ds_key, fd, w, h in row:
            cid = ss.create_chart(name, ids[ds_key], fd, [dash_id], description=question)
            chart_ids.append(cid)
            built.append(("chart", (cid, name), w, h))
        rows.append(built)
    fresh_id = ss.create_chart(f"{title}: last refreshed", ids["fresh"],
                               raw(["last_refreshed_at", "latest_source_month", "latest_month_completeness",
                                    "data_start_date", "data_end_date"], 1), [dash_id])
    rows.append([("chart", (fresh_id, "Data freshness"), 5, 22), ("markdown", footer, 7, 40)])
    meta = {"native_filter_configuration": native_filters(ids["trips"], chart_ids),
            "cross_filters_enabled": True, "color_scheme": "supersetColors", "refresh_frequency": 0,
            "chart_configuration": {str(c): {"id": c, "crossFilters": {"scope": "global", "chartsInScope": chart_ids}}
                                    for c in chart_ids}}
    ss.put(f"/api/v1/dashboard/{dash_id}", {"position_json": json.dumps(layout(rows)),
                                            "json_metadata": json.dumps(meta)})
    print(f"  dashboard '{title}' -> id {dash_id}, {len(chart_ids) + 1} charts")
    return dash_id, chart_ids + [fresh_id]


def main():
    db_id = ensure_database()
    print("database id", db_id)
    metrics, cat = catalogue_metrics(db_id)
    print(f"loaded {len(metrics)} governed metrics from analytics.metric_catalogue")
    ids = {
        "trips": ensure_dataset(db_id, "trips", "CERTIFIED trip-level dataset (star schema, pre-joined). "
                                "Use governed metrics only.", metrics, "pickup_date"),
        "fresh": ensure_dataset(db_id, "data_freshness", "Last refresh and completeness of the latest month."),
        "dq": ensure_dataset(db_id, "quality_summary", "Records by month, quality status and issue.",
                             [{"metric_name": "records", "expression": "SUM(records)", "verbose_name": "Records (sampled)"}]),
        "recon": ensure_dataset(db_id, "reconciliation_bronze_silver", "Bronze vs silver vs gold reconciliation."),
        "health": ensure_dataset(db_id, "pipeline_health", "Operational signals per Airflow run."),
        "kpis": ensure_dataset(db_id, "monthly_kpis", "Reference governed KPIs by month."),
        "catalogue": ensure_dataset(db_id, "metric_catalogue", "Governed metric definitions."),
    }
    print("datasets", ids)
    ins = insights(db_id, cat)
    built = {}

    built["exec"] = build_dashboard(
        "1. Executive Pulse", "executive-pulse", "Are Yellow Taxi trips and revenue healthy?", *ins["exec"], [
            [("Trips", "trips", big("trips", "valid trips, Oct 2024 to Mar 2025"), 3, 30),
             ("Total revenue", "trips", big("total_revenue", "USD, incl. tolls and fees", "$,.0f"), 3, 30),
             ("Average fare", "trips", big("avg_fare", "USD per valid trip", "$,.2f"), 3, 30),
             ("Valid-trip rate", "trips", big("valid_trip_rate", "share of all records", ".1%"), 3, 30)],
            [("Weekly trips", "trips", line(["trips"], "P1W"), 6, 50),
             ("Weekly revenue", "trips", line(["total_revenue"], "P1W", fmt="$,.0f"), 6, 50)],
            [("What drives revenue: monthly components", "trips",
              table(["pickup_month"], ["trips", "total_revenue", "avg_fare", "avg_distance", "congestion_fee_revenue",
                                       "valid_trip_rate"], "pickup_month", 12, asc=True), 7, 45),
             ("Trips by borough by month (click a borough to cross-filter)", "trips",
              bar("pickup_date", ["trips"], ["pickup_borough"], "P1M", stack="Stack"), 5, 45)],
        ], ids, ["trips", "total_revenue", "avg_fare", "avg_distance", "congestion_fee_revenue", "valid_trip_rate"])

    built["demand"] = build_dashboard(
        "2. Demand Rhythm", "demand-rhythm", "When should capacity and service attention increase?", *ins["demand"], [
            [("Trips by hour, one line per day of week", "trips", hourly("trips", "day_name"), 7, 55),
             ("Trips by service period and day type", "trips", bar("day_part", ["trips"], ["day_type"]), 5, 55)],
            [("Trips per active hour by hour and borough", "trips",
              bar("pickup_hour", ["trips_per_active_hour"], ["pickup_borough"],
                  extra="pickup_borough in ('Manhattan','Queens','Brooklyn')"), 6, 50),
             ("Airport vs city trips by hour", "trips", bar("pickup_hour", ["trips"], ["is_airport_trip"]), 6, 50)],
            [("Weekly trips by day type (seasonality, holidays)", "trips", line(["trips"], "P1W", ["day_type"]), 12, 45)],
        ], ids, ["trips", "trips_per_active_hour", "airport_trips"])

    built["geo"] = build_dashboard(
        "3. Geography and Route Opportunities", "geography-routes", "Where is the value moving?", *ins["geo"], [
            [("Top pickup zones", "trips", table(["pickup_borough", "pickup_zone"],
                                                 ["trips", "total_revenue", "avg_fare", "revenue_per_mile"], "trips", 20), 6, 60),
             ("Top routes", "trips", table(["route"], ["trips", "total_revenue", "revenue_per_mile", "avg_duration"],
                                           "trips", 20, extra="pickup_zone <> dropoff_zone"), 6, 60)],
            [("Trips by pickup borough", "trips", bar("pickup_borough", ["trips"], horizontal=True), 4, 45),
             ("Demand mix: airport, Manhattan core, outer boroughs", "trips", pie("pickup_area_group", "trips"), 4, 45),
             ("Where airport trips go (drop-off borough)", "trips",
              table(["dropoff_borough"], ["airport_trips", "avg_distance", "avg_fare"], "airport_trips", 10,
                    extra="is_airport_trip"), 4, 45)],
            [("Zone and period with longest average duration (min 200 sampled trips)", "trips",
              table(["pickup_zone", "day_part"], ["avg_duration", "avg_distance", "trips"], "avg_duration", 15,
                    having="COUNT(*) >= 200"), 12, 45)],
        ], ids, ["trips", "total_revenue", "avg_fare", "revenue_per_mile", "avg_duration", "airport_trips"])

    built["fare"] = build_dashboard(
        "4. Fare, Payment and Customer Signals", "fare-payment", "What is changing in trip economics?", *ins["fare"], [
            [("Average fare and tip over time", "trips", line(["avg_fare", "avg_tip"], "P1W", fmt="$,.2f"), 6, 50),
             ("Tip rate by fare band (card trips)", "trips", bar("fare_band", ["tip_rate"], fmt=".1%"), 6, 50)],
            [("Payment mix by month", "trips", bar("pickup_date", ["trips"], ["payment_type_name"], "P1M", stack="Expand"), 6, 50),
             ("Tip rate by trip length", "trips", bar("distance_band", ["tip_rate"], ["payment_type_name"],
                                                      extra="payment_type_name = 'Credit card'", fmt=".1%"), 6, 50)],
            [("Rate codes: fare, distance, duration", "trips",
              table(["rate_code_name"], ["trips", "avg_fare", "avg_distance", "avg_duration", "revenue_per_mile"], "trips", 10), 6, 45),
             ("Congestion fee revenue by week (from 5 Jan 2025)", "trips",
              bar("pickup_date", ["congestion_fee_revenue"], grain="P1W", fmt="$,.0f"), 6, 45)],
        ], ids, ["avg_fare", "avg_tip", "tip_rate", "trips", "avg_distance", "avg_duration", "revenue_per_mile",
                 "congestion_fee_revenue"])

    built["quality"] = build_dashboard(
        "5. Service Efficiency and Anomalies", "efficiency-anomalies", "Where should leaders look closer?", *ins["quality"], [
            [("Bronze to silver to gold reconciliation", "recon",
              raw(["source_month", "bronze_rows", "silver_rows", "gold_rows", "valid_rows", "suspicious_rows",
                   "invalid_rows", "invalid_pct", "row_counts_reconcile"], 12), 12, 40)],
            [("Excluded and flagged records by reason", "dq",
              {"viz_type": "echarts_timeseries_bar", "x_axis": "primary_issue", "metrics": ["records"],
               "groupby": ["quality_status"], "adhoc_filters": [{"clause": "WHERE", "expressionType": "SQL",
                                                                 "sqlExpression": "quality_status <> 'valid'"}],
               "orientation": "horizontal", "stack": "Stack", "row_limit": 100, "show_legend": True}, 6, 50),
             ("Valid-trip rate by vendor and month", "trips",
              line(["valid_trip_rate"], "P1M", ["vendor_name"], fmt=".1%"), 6, 50)],
            [("Slowest routes (avg duration, min 30 sampled trips)", "trips",
              table(["route", "day_part"], ["avg_duration", "avg_distance", "trips"], "avg_duration", 15,
                    having="COUNT(*) >= 30"), 6, 45),
             ("Pipeline health signals (Airflow)", "health",
              raw(["recorded_at", "signal", "value", "threshold", "status", "detail"], 30), 6, 45)],
        ], ids, ["valid_trip_rate", "avg_duration", "avg_distance", "trips"])

    built["city"] = build_dashboard(
        "6. City and Airport Strategy", "city-airport-strategy", "What action should we take next?", *ins["city"], [
            [("Airport trips by hour: weekday vs weekend vs holiday", "trips",
              hourly("airport_trips", "day_type", extra="is_airport_trip"), 6, 55),
             ("Area mix over time", "trips", bar("pickup_date", ["trips"], ["pickup_area_group"], "P1M", stack="Expand"), 6, 55)],
            [("Demand vs revenue by zone (lowest volume first: demand proxy)", "trips",
              table(["pickup_borough", "pickup_zone"], ["trips", "total_revenue", "revenue_per_mile"], "trips", 20,
                    extra="pickup_borough not in ('Unknown','N/A','EWR')", asc=True), 6, 50),
             ("Estimated CO2 by pickup borough (ESTIMATE, 0.40 kg/mile)", "trips",
              bar("pickup_borough", ["est_co2_kg"], fmt=",.0f", horizontal=True), 6, 50)],
        ], ids, ["airport_trips", "trips", "total_revenue", "revenue_per_mile", "est_co2_kg"])

    # Q6.4 consistency evidence: one saved chart reproducing a catalogue metric for one month
    for c in ss.get("/api/v1/chart/", params={"q": "(filters:!((col:slice_name,opr:sw,value:'Consistency check')),page_size:100)"})["result"]:
        ss.delete(f"/api/v1/chart/{c['id']}")
    check = ss.create_chart("Consistency check: trips and revenue, Mar 2025", ids["trips"],
                            {"viz_type": "table", "query_mode": "aggregate", "groupby": [],
                             "metrics": ["trips", "total_revenue", "avg_fare"],
                             "adhoc_filters": [{"clause": "WHERE", "subject": "pickup_date", "operator": "TEMPORAL_RANGE",
                                                "comparator": "2025-03-01 : 2025-04-01", "expressionType": "SIMPLE"}],
                             "row_limit": 10})
    print("consistency chart id", check)

    bad = []
    for name, (dash_id, charts) in built.items():
        for cid in charts + ([check] if name == "city" else []):
            try:
                ss.chart_data(cid)
            except Exception as e:
                bad.append((cid, str(e)[:300]))
    print("chart data checks:", "ALL OK" if not bad else bad)
    print("Done. Open http://localhost:8088/dashboard/list/")


if __name__ == "__main__":
    main()
