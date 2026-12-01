"""
Deterministic, governed query engine (Q8.4, Q9). The LLM never writes SQL. A validated plan is
compiled into a parameterised template whose SELECT expressions are the catalogue formulas, then
checked with SQLGlot (single read-only SELECT on the allow-listed table) and run as ai_reader.
"""
from __future__ import annotations

import os
import time
from datetime import date, timedelta

import psycopg2.extras
import sqlglot
from sqlglot import exp

from catalogue import ALLOWED_TABLE, DIMENSIONS, FILTER_FIELDS, Catalogue, connect

MAX_ROWS = int(os.getenv("AI_MAX_ROWS", "500"))


class QueryRejected(Exception):
    pass


def validate_sql(sql: str):
    """Defence in depth: even our own generated SQL must pass these checks."""
    try:
        statements = sqlglot.parse(sql, read="postgres")
    except Exception as e:
        raise QueryRejected(f"SQL does not parse: {e}")
    if len(statements) != 1:
        raise QueryRejected("exactly one statement is allowed")
    st = statements[0]
    if not isinstance(st, exp.Select):
        raise QueryRejected(f"only SELECT is allowed, got {type(st).__name__}")
    for node in st.walk():
        if isinstance(node, (exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter, exp.Command)):
            raise QueryRejected(f"forbidden operation {type(node).__name__}")
    tables = {f"{t.db}.{t.name}" if t.db else t.name for t in st.find_all(exp.Table)}
    if tables - {ALLOWED_TABLE}:
        raise QueryRejected(f"table(s) not allowed: {sorted(tables - {ALLOWED_TABLE})}")
    return True


def _where(plan, date_range):
    clauses, params = ["1=1"], []
    if date_range:
        clauses.append("pickup_date >= %s and pickup_date < %s")
        params += [date_range[0], date_range[1]]
    for f in plan.filters:
        col = FILTER_FIELDS[f.field]
        clauses.append(f"{col} = any(%s)")
        params.append(list(f.values))
    return " and ".join(clauses), params


def build_sql(plan, cat: Catalogue, date_range=None):
    dims = [DIMENSIONS[d] for d in plan.group_by]
    select = [f'{c} as "{c}"' for c in dims]
    select += [f'{cat.metrics[m]["formula_sql"]} as "{m}"' for m in plan.metrics]
    where, params = _where(plan, date_range)
    sql = f"select {', '.join(select)} from {ALLOWED_TABLE} where {where}"
    if dims:
        sql += " group by " + ", ".join(str(i + 1) for i in range(len(dims)))
        # F5: order by time ONLY for trends/line charts. For rankings ("which month had the most trips")
        # order by the metric, otherwise "top 1" returns the earliest period instead of the largest.
        time_dims = {"pickup_date", "pickup_week", "pickup_month", "pickup_hour"}
        if plan.intent == "trend" or (plan.chart == "line" and plan.intent != "ranking") or \
                (set(dims) <= time_dims and plan.limit >= 24 and plan.intent not in ("ranking",)):
            sql += " order by 1"
        else:
            sql += f' order by "{plan.metrics[0]}" {"asc" if plan.sort == "asc" else "desc"} nulls last'
    sql += f" limit {min(plan.limit if dims else 1, MAX_ROWS)}" if dims else ""
    return sql, params


def run_sql(sql, params):
    validate_sql(sql.replace("%s", "NULL"))
    t0 = time.time()
    with connect() as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql, params)
        rows = [dict(r) for r in cur.fetchmany(MAX_ROWS)]
    for r in rows:
        for k, v in r.items():
            if hasattr(v, "is_finite"):           # Decimal -> float for JSON
                r[k] = float(v)
            elif isinstance(v, date):
                r[k] = v.isoformat()
    return rows, round((time.time() - t0) * 1000)


def previous_range(dr, mode):
    start, end = dr
    if mode == "previous_month":
        ps = (start.replace(day=1) - timedelta(days=1)).replace(day=1)
        pe = start.replace(day=1)
        return ps, pe
    length = end - start
    return start - length, start


def execute(plan, cat: Catalogue):
    """Returns (result dict, provenance dict)."""
    dr = (plan.date_range.start, plan.date_range.end) if plan.date_range else \
         (cat.data_start, cat.data_end + timedelta(days=1))
    sql, params = build_sql(plan, cat, dr)
    rows, ms = run_sql(sql, params)
    result = {"rows": rows, "row_count": len(rows)}
    queries = [{"sql": sql, "params": [str(p) for p in params], "ms": ms}]

    if plan.comparison != "none":
        pr = previous_range(dr, plan.comparison)
        if pr[0] < cat.data_start:
            result["comparison_note"] = (f"Previous period {pr[0]}..{pr[1]} starts before available data "
                                         f"({cat.data_start}); comparison is partial or unavailable.")
        psql, pparams = build_sql(plan.model_copy(update={"limit": 50}), cat, pr)
        prow, pms = run_sql(psql, pparams)
        queries.append({"sql": psql, "params": [str(p) for p in pparams], "ms": pms})
        keycols = [DIMENSIONS[d] for d in plan.group_by]
        prev_by_key = {tuple(r[k] for k in keycols): r for r in prow}
        cur_rows = rows
        if plan.group_by:     # recompute current with a high limit so every key can be compared
            csql, cparams = build_sql(plan.model_copy(update={"limit": 50}), cat, dr)
            cur_rows, _ = run_sql(csql, cparams)
        merged = []
        for r in cur_rows:
            p = prev_by_key.get(tuple(r[k] for k in keycols), {})
            row = dict(r)
            for m in plan.metrics:
                row[f"{m}_previous"] = p.get(m)
                if p.get(m) not in (None, 0) and r.get(m) is not None:
                    row[f"{m}_change"] = r[m] - p[m]
                    row[f"{m}_change_pct"] = round(100.0 * (r[m] - p[m]) / p[m], 2)
            merged.append(row)
        m0 = f"{plan.metrics[0]}_change"
        if plan.sort in ("change_asc", "change_desc"):
            has = sorted([r for r in merged if r.get(m0) is not None], key=lambda r: r[m0],
                         reverse=plan.sort == "change_desc")
            merged = has + [r for r in merged if r.get(m0) is None]
        result = {"rows": merged[:plan.limit], "row_count": len(merged[:plan.limit]),
                  "previous_period": [str(pr[0]), str(pr[1])], **({k: v for k, v in result.items()
                                                                   if k == "comparison_note"})}

    provenance = {
        "metrics": {m: {"label": cat.metrics[m]["label"], "formula": cat.metrics[m]["formula_sql"],
                        "filters": cat.metrics[m]["filters"], "owner": cat.metrics[m]["owner"],
                        "is_proxy": str(cat.metrics[m]["is_proxy"]).lower() == "true"} for m in plan.metrics},
        "source": f"{ALLOWED_TABLE} (dbt model; NYC TLC Yellow Taxi, 10% systematic sample scaled by sample_weight)",
        "source_period": [str(dr[0]), str(dr[1] - timedelta(days=1))],
        "data_available": [str(cat.data_start), str(cat.data_end)],
        "last_refreshed": cat.last_refreshed,
        "filters": [f.model_dump() for f in plan.filters],
        "group_by": plan.group_by,
        "queries": queries,
    }
    return result, provenance
