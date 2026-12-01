"""
Thin Superset REST API client (Superset 4.1). Used by setup_superset.py (dashboards as code)
and mirrored by the AI app for Q8 draft-dashboard creation.
"""
from __future__ import annotations

import json
import os
import time

import uuid

import requests


class Superset:
    def __init__(self, base=None, user=None, password=None):
        self.base = (base or os.getenv("SUPERSET_URL", "http://localhost:8088")).rstrip("/")
        self.s = requests.Session()
        self._login(user or os.environ.get("SUPERSET_ADMIN_USER", "admin"),
                    password or os.environ.get("SUPERSET_ADMIN_PASSWORD", "admin"))

    def _login(self, user, password):
        for attempt in range(30):
            try:
                r = self.s.post(f"{self.base}/api/v1/security/login",
                                json={"username": user, "password": password, "provider": "db", "refresh": True},
                                timeout=15)
                r.raise_for_status()
                break
            except Exception as e:
                if attempt == 29:
                    raise
                print(f"waiting for Superset ({e})")
                time.sleep(5)
        self.s.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        csrf = self.s.get(f"{self.base}/api/v1/security/csrf_token/", timeout=15).json()["result"]
        self.s.headers.update({"X-CSRFToken": csrf, "Referer": self.base})

    def _req(self, method, path, **kw):
        r = self.s.request(method, f"{self.base}{path}", timeout=120, **kw)
        if r.status_code >= 400:
            raise RuntimeError(f"{method} {path} -> {r.status_code}: {r.text[:600]}")
        return r.json() if r.text else {}

    def get(self, path, **kw): return self._req("GET", path, **kw)
    def post(self, path, body): return self._req("POST", path, json=body)
    def put(self, path, body): return self._req("PUT", path, json=body)
    def delete(self, path): return self._req("DELETE", path)

    # ---------------------------------------------------------------- lookups
    def _find(self, resource, field, value):
        q = f"(filters:!((col:{field},opr:eq,value:'{value}')),page_size:100)"
        res = self.get(f"/api/v1/{resource}/", params={"q": q})["result"]
        return res[0] if res else None

    def find_database(self, name): return self._find("database", "database_name", name)
    def find_dashboard(self, slug): return self._find("dashboard", "slug", slug)

    def find_dataset(self, schema, table):
        q = f"(filters:!((col:table_name,opr:eq,value:'{table}'),(col:schema,opr:eq,value:'{schema}')),page_size:100)"
        res = self.get("/api/v1/dataset/", params={"q": q})["result"]
        return res[0] if res else None

    # ---------------------------------------------------------------- sql
    def sql(self, database_id, sql, schema="analytics"):
        body = {"database_id": database_id, "sql": sql, "schema": schema, "runAsync": False,
                "json": True, "queryLimit": 10000, "select_as_cta": False, "tab": "setup"}
        res = self._req("POST", "/api/v1/sqllab/execute/", json=body)
        return res.get("data", [])

    # ---------------------------------------------------------------- charts
    def create_chart(self, name, dataset_id, form_data, dashboard_ids=(), description=""):
        form_data = {**form_data, "datasource": f"{dataset_id}__table"}
        body = {"slice_name": name, "viz_type": form_data["viz_type"], "datasource_id": dataset_id,
                "datasource_type": "table", "params": json.dumps(form_data),
                "query_context": json.dumps(build_query_context(dataset_id, form_data)),
                "query_context_generation": True,
                "description": description, "dashboards": list(dashboard_ids)}
        return self.post("/api/v1/chart/", body)["id"]

    def chart_data(self, chart_id):
        return self.get(f"/api/v1/chart/{chart_id}/data/")


def _metric_list(fd):
    if "metrics" in fd:
        return list(fd["metrics"])
    if "metric" in fd:
        return [fd["metric"]]
    return []


def build_query_context(dataset_id, fd):
    """Builds the query_context Superset saves with a chart, so /chart/{id}/data works over the API."""
    viz = fd["viz_type"]
    columns, metrics = [], _metric_list(fd)
    if viz == "table" and fd.get("query_mode") == "raw":
        columns, metrics = list(fd["all_columns"]), []
    else:
        x = fd.get("x_axis")
        if x:
            if fd.get("time_grain_sqla"):
                columns.append({"timeGrain": fd["time_grain_sqla"], "columnType": "BASE_AXIS",
                                "sqlExpression": x, "label": x, "expressionType": "SQL"})
            else:
                columns.append(x)
        gb = fd.get("groupby") or []
        columns += [gb] if isinstance(gb, str) else list(gb)
    filters = []
    extras = {"where": "", "having": ""}
    for f in fd.get("adhoc_filters", []):
        if f.get("expressionType") == "SQL" and f.get("clause") == "HAVING":
            extras["having"] = (extras["having"] + " AND " if extras["having"] else "") + f"({f['sqlExpression']})"
        elif f.get("expressionType") == "SQL":
            extras["where"] = (extras["where"] + " AND " if extras["where"] else "") + f"({f['sqlExpression']})"
        else:
            filters.append({"col": f["subject"], "op": f["operator"], "val": f.get("comparator")})
    order = fd.get("timeseries_limit_metric") or (metrics[0] if metrics else None)
    q = {"columns": columns, "metrics": metrics, "filters": filters, "extras": extras,
         "row_limit": fd.get("row_limit", 10000), "orderby": [[order, False]] if order and viz == "table" else [],
         "time_range": next((f["val"] for f in filters if f["op"] == "TEMPORAL_RANGE"), "No filter"),
         "granularity": next((f["col"] for f in filters if f["op"] == "TEMPORAL_RANGE"), None)}
    return {"datasource": {"id": dataset_id, "type": "table"}, "force": False, "queries": [q],
            "form_data": fd, "result_format": "json", "result_type": "full"}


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


