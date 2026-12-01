"""
Dashboard audit (Q7, Q13): lists every chart on the six dashboards and checks each one through
the chart data API. Read-only; changes nothing.

  docker compose exec -T superset python - < infra/superset/audit_dashboards.py
  docker compose exec -T superset python - --json < infra/superset/audit_dashboards.py   # machine-readable

A chart FAILS if the data API errors, returns no rows, returns a metric column that is entirely
NULL, or returns a NULL dimension value (which Superset draws as a "<NULL>" series).
Exit code 1 if any chart fails.
"""
from __future__ import annotations

import json
import sys

sys.path.insert(0, "/app")
from superset_api import Superset  # noqa: E402

SLUGS = ["executive-pulse", "demand-rhythm", "geography-routes", "fare-payment",
         "efficiency-anomalies", "city-airport-strategy"]


def describe(params):
    fd = json.loads(params or "{}")
    dims = []
    if fd.get("x_axis"):
        dims.append(fd["x_axis"] + (f" [{fd['time_grain_sqla']}]" if fd.get("time_grain_sqla") else ""))
    gb = fd.get("groupby") or []
    dims += [gb] if isinstance(gb, str) else list(gb)
    if fd.get("query_mode") == "raw":
        dims = list(fd.get("all_columns", []))
    metrics = fd.get("metrics") or ([fd["metric"]] if fd.get("metric") else [])
    metrics = [m if isinstance(m, str) else m.get("label", "adhoc") for m in metrics]
    return fd.get("viz_type"), dims, metrics


def check(ss, cid):
    try:
        res = ss.chart_data(cid)["result"]
    except Exception as e:  # noqa: BLE001
        return False, f"ERROR {str(e)[:200]}", 0
    problems, rows = [], 0
    for r in res:
        if r.get("error"):
            problems.append(f"error: {r['error'][:150]}")
            continue
        data, cols = r.get("data") or [], r.get("colnames") or []
        rows += len(data)
        if not data:
            problems.append("no rows")
            continue
        numeric = [c for c in cols if any(isinstance(d.get(c), (int, float)) for d in data)]
        for c in cols:
            vals = [d.get(c) for d in data]
            if all(v is None for v in vals):
                problems.append(f"column '{c}' all NULL")
            elif c not in numeric and any(v is None for v in vals):
                problems.append(f"NULL dimension value in '{c}' ({sum(v is None for v in vals)} rows)")
    return not problems, "; ".join(problems) or "ok", rows


def main():
    ss = Superset()
    out, failed = [], 0
    for slug in SLUGS:
        d = ss.find_dashboard(slug)
        if not d:
            print(f"MISSING dashboard {slug}")
            failed += 1
            continue
        charts = sorted(ss.get(f"/api/v1/dashboard/{d['id']}/charts")["result"], key=lambda c: c["id"])
        if "--json" not in sys.argv:
            print(f"\n=== {d['dashboard_title']} (id {d['id']}, {len(charts)} charts)")
        for c in charts:
            viz, dims, metrics = describe(c["form_data"] and json.dumps(c["form_data"]))
            ok, msg, rows = check(ss, c["id"])
            failed += not ok
            rec = {"dashboard": d["dashboard_title"], "chart_id": c["id"], "chart": c["slice_name"], "viz": viz,
                   "dimensions": dims, "metrics": metrics, "rows": rows, "ok": ok, "detail": msg}
            out.append(rec)
            if "--json" not in sys.argv:
                print(f"  [{'OK ' if ok else 'BAD'}] {c['id']:>4} {c['slice_name'][:70]:<70} rows={rows:<5} "
                      f"{viz} | dims={dims} | metrics={metrics}" + ("" if ok else f"  <-- {msg}"))
    if "--json" in sys.argv:
        print(json.dumps(out, default=str))
    else:
        print(f"\n{len(out)} charts checked, {failed} failed")
    sys.exit(1 if failed else 0)


main()
