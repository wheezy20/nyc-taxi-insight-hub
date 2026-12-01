"""
NYC Taxi Insight Hub: AI analytics assistant (Q8, Q9).

  Manager question -> LLM plan (structured JSON) -> schema + policy validation
  -> governed template over analytics.trips -> PostgreSQL as ai_reader (read-only, 10s timeout)
  -> deterministic result + provenance -> LLM narrative (numbers checked) + chart + follow-up

Endpoints
  GET  /                      chat + report-builder UI
  POST /api/ask               conversational question (session aware)
  POST /api/session/reset     clear active filters / context
  POST /api/report/plan       Q8: ReportRequest -> preview data + narrative + DRAFT Superset dashboard
  POST /api/report/publish    Q8: publish the draft, only with explicit confirmation
  GET  /api/catalogue         governed metrics the assistant can use
  GET  /api/status            model + warehouse status
  GET  /api/logs              recent guardrail/validation log entries
"""
from __future__ import annotations

import json
import logging
import os
import time
import uuid
from collections import deque
from datetime import timedelta
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

import catalogue as catalogue_mod
import llm
import query
from catalogue import DIMENSIONS, Catalogue
from schemas import QueryPlan, ReportRequest

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("assistant")
LOG_DIR = Path(os.getenv("APP_LOG_DIR", "/app/logs"))
LOG_DIR.mkdir(parents=True, exist_ok=True)
RECENT = deque(maxlen=300)
SESSIONS: dict[str, dict] = {}
DRAFTS: dict[str, dict] = {}
DEFAULT_VARIANT = os.getenv("PROMPT_VARIANT", "v3_guarded")

app = FastAPI(title="NYC Taxi Insight Hub - AI Assistant")


def audit(event: str, **kw):
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event, **kw}
    RECENT.append(rec)
    with open(LOG_DIR / "assistant.jsonl", "a") as f:
        f.write(json.dumps(rec, default=str) + "\n")
    log.info("%s %s", event, json.dumps(kw, default=str)[:400])


def cat() -> Catalogue:
    try:
        return catalogue_mod.load()
    except Exception as e:
        raise HTTPException(503, f"Warehouse unavailable: {type(e).__name__}. Dashboards may still work.")


class Ask(BaseModel):
    question: str
    session_id: str | None = None
    variant: str | None = None
    narrate: bool = True


class ReportIn(BaseModel):
    request: str
    variant: str | None = None


class PublishIn(BaseModel):
    draft_id: str
    confirm: bool = False
    replace_existing: bool = False


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/")
def ui():
    return FileResponse(Path(__file__).parent / "static" / "index.html")


@app.get("/api/status")
def status():
    try:
        c = catalogue_mod.load()
        wh = {"reachable": True, "data": [str(c.data_start), str(c.data_end)], "last_refreshed": c.last_refreshed,
              "metrics": len(c.metrics)}
    except Exception as e:
        wh = {"reachable": False, "error": type(e).__name__}
    return {"model": llm.model_status(), "warehouse": wh, "prompt_variant": DEFAULT_VARIANT}


@app.get("/api/catalogue")
def get_catalogue():
    c = cat()
    return {"metrics": c.metrics, "dimensions": list(DIMENSIONS), "filters": {k: v[:60] for k, v in c.values.items()},
            "data_available": [str(c.data_start), str(c.data_end)], "last_refreshed": c.last_refreshed}


@app.get("/api/logs")
def logs(n: int = 50):
    return list(RECENT)[-n:]


@app.post("/api/session/reset")
def reset(body: dict):
    sid = body.get("session_id")
    SESSIONS.pop(sid, None)
    audit("session_reset", session_id=sid)
    return {"session_id": sid, "active": {}}


def _context_from(plan: QueryPlan) -> dict:
    return {"metrics": plan.metrics, "group_by": plan.group_by, "filters": [f.model_dump() for f in plan.filters],
            "date_range": plan.date_range.model_dump(mode="json") if plan.date_range else None,
            "comparison": plan.comparison}


@app.post("/api/ask")
def ask(body: Ask):
    c = cat()
    sid = body.session_id or uuid.uuid4().hex[:12]
    sess = SESSIONS.setdefault(sid, {"context": None, "history": []})
    variant = body.variant or DEFAULT_VARIANT
    t0 = time.time()
    resp = {"session_id": sid, "question": body.question, "prompt_variant": variant}

    # 1. plan (LLM) with graceful fallback
    try:
        plan, trace = llm.plan(body.question, c, sess["context"], variant)
        resp["planner"] = "llm"
    except llm.ModelUnavailable as e:
        audit("model_unavailable", session_id=sid, error=str(e))
        try:
            plan, trace = llm.fallback_plan(body.question, c, sess["context"]), {"fallback": True}
        except Exception as fe:
            return {**resp, "status": "error", "message": f"The language model is offline and the keyword fallback "
                    f"could not interpret the question ({fe}). Please use the dashboards or rephrase."}
        resp["planner"] = "fallback_keyword (LLM offline)"
        resp["warning"] = "The language model is unavailable. A simple keyword planner was used; check the plan."
    except ValueError as e:
        audit("plan_rejected", session_id=sid, question=body.question, variant=variant, error=str(e)[:500])
        return {**resp, "status": "rejected", "message": "I could not turn that into a valid request using approved "
                "metrics and filters. Try naming a metric (e.g. trips, revenue, average fare) and a period.",
                "validation_error": str(e)[:500], "active_context": sess["context"]}

    resp["plan"] = plan.model_dump(mode="json")
    resp["trace"] = trace
    audit("plan_accepted", session_id=sid, question=body.question, variant=variant, plan=resp["plan"],
          attempts=len(trace.get("attempts", [])), guard=trace.get("guard"))

    if plan.intent == "unsupported":
        sess["history"].append({"q": body.question, "status": "unsupported"})
        return {**resp, "status": "unsupported", "message": plan.unsupported_reason or "That cannot be answered "
                "from the approved trip metrics.", "active_context": sess["context"]}
    if plan.intent == "clarify":
        return {**resp, "status": "clarify", "message": plan.clarification_question, "active_context": sess["context"]}

    # F8: never silently combine or resolve contradictory filters; ask the user instead
    conflicts = llm.filter_conflicts(body.question, resp["plan"].get("filters"), sess["context"])
    if conflicts:
        audit("filter_conflict", session_id=sid, question=body.question, conflicts=conflicts)
        return {**resp, "status": "clarify", "message": "Conflicting filters: " + "; ".join(conflicts) + ".",
                "conflicts": conflicts, "active_context": sess["context"]}

    # 2. governed query
    try:
        result, prov = query.execute(plan, c)
    except query.QueryRejected as e:
        audit("sql_rejected", session_id=sid, error=str(e))
        return {**resp, "status": "rejected", "message": f"Query blocked by SQL policy: {e}"}
    except Exception as e:
        audit("query_failed", session_id=sid, error=f"{type(e).__name__}: {e}"[:400])
        msg = "The query took too long and was stopped (10s limit)." if "timeout" in str(e).lower() \
            else "The warehouse query failed. Try a narrower period or fewer breakdowns."
        return {**resp, "status": "error", "message": msg}

    # A scalar aggregate over zero matching trips returns 0/NULL rather than no rows: treat as empty.
    if not plan.group_by and result["rows"] and all(not result["rows"][0].get(m) for m in plan.metrics):
        result["rows"] = []
        result["row_count"] = 0
    sess["context"] = _context_from(plan)
    sess["history"].append({"q": body.question, "status": "answered"})
    resp.update(status="answered" if result["rows"] else "empty", result=result, provenance=prov,
                active_context=sess["context"])
    audit("query_executed", session_id=sid, rows=result["row_count"], sql=[q["sql"] for q in prov["queries"]],
          params=[q["params"] for q in prov["queries"]])

    if not result["rows"]:
        resp["narrative"] = {"narrative": "No trips matched these filters and dates. Try widening the period or "
                             "removing a filter.", "follow_up_question": "Remove the most restrictive filter?"}
        return resp

    # 3. narrative (LLM) with number check; deterministic template if the model is down
    if body.narrate:
        try:
            resp["narrative"] = llm.narrate(body.question, plan, result, prov)
            if "narrative_rejected" in resp["narrative"]:
                audit("narrative_rejected", session_id=sid, **resp["narrative"]["narrative_rejected"])
        except Exception as e:
            resp["narrative"] = {"narrative": llm.template_narrative(plan, result, prov),
                                 "follow_up_question": "Break this down by pickup borough?",
                                 "note": f"template narrative ({type(e).__name__})"}
    limitations = []
    if any(d["is_proxy"] for d in prov["metrics"].values()):
        limitations.append("One or more metrics are proxies/estimates; see definitions.")
    if "avg_tip" in plan.metrics or "tip_rate" in plan.metrics:
        limitations.append("Tips are recorded for card payments only; cash tips are unknown.")
    if result.get("comparison_note"):
        limitations.append(result["comparison_note"])
    limitations.append("Volumes are estimated from a 10% systematic sample (sample_weight = 10).")
    resp["limitations"] = limitations
    resp["elapsed_ms"] = round((time.time() - t0) * 1000)
    return resp


# ---------------------------------------------------------------- Q8 report / dashboard builder
GRAIN = {"day": ("date", "P1D"), "week": ("week", "P1W"), "month": ("month", "P1M")}


def _chart_plan(spec, req: ReportRequest) -> QueryPlan:
    group = [GRAIN[spec.time_grain][0]] if spec.time_grain else ([spec.group_by] if spec.group_by else [])
    dr = spec.date_range or req.date_range
    return QueryPlan(intent="report", metrics=spec.metrics, group_by=group, filters=req.filters,
                     date_range=dr, limit=50, chart=spec.chart_type)


def _superset_form(spec, req: ReportRequest, c: Catalogue):
    dr = spec.date_range or req.date_range
    window = f"{dr.start} : {dr.end}" if dr else f"{c.data_start} : {c.data_end + timedelta(days=1)}"
    filters = [{"clause": "WHERE", "subject": "pickup_date", "operator": "TEMPORAL_RANGE", "comparator": window,
                "expressionType": "SIMPLE"}]
    for f in req.filters:
        filters.append({"clause": "WHERE", "subject": catalogue_mod.FILTER_FIELDS[f.field], "operator": "IN",
                        "comparator": list(f.values), "expressionType": "SIMPLE"})
    if spec.chart_type == "big_number":
        return {"viz_type": "big_number_total", "metric": spec.metrics[0], "adhoc_filters": filters}
    if spec.chart_type in ("line", "bar"):
        fd = {"viz_type": "echarts_timeseries_line" if spec.chart_type == "line" else "echarts_timeseries_bar",
              "metrics": spec.metrics, "groupby": [DIMENSIONS[spec.group_by]] if spec.group_by and spec.time_grain else [],
              "adhoc_filters": filters, "row_limit": 10000, "show_legend": True, "rich_tooltip": True}
        if spec.time_grain:
            fd.update(x_axis="pickup_date", time_grain_sqla=GRAIN[spec.time_grain][1])
        else:
            fd["x_axis"] = DIMENSIONS.get(spec.group_by or "pickup_borough", "pickup_borough")
        return fd
    return {"viz_type": "table", "query_mode": "aggregate", "groupby": [DIMENSIONS[spec.group_by]] if spec.group_by else [],
            "metrics": spec.metrics, "all_columns": [], "adhoc_filters": filters, "row_limit": 50}


@app.post("/api/report/plan")
def report_plan(body: ReportIn):
    c = cat()
    variant = body.variant or DEFAULT_VARIANT
    try:
        req, trace = llm.plan(body.request, c, None, variant, kind="report")
    except llm.ModelUnavailable as e:
        return {"status": "error", "message": f"The language model is unavailable ({e}). Report drafting needs the "
                "planner; existing dashboards are unaffected."}
    except ValueError as e:
        audit("report_rejected", request=body.request, error=str(e)[:500])
        return {"status": "rejected", "message": "The report request did not validate against the governed catalogue.",
                "validation_error": str(e)[:500]}
    spec = req.model_dump(mode="json")
    audit("report_planned", request=body.request, spec=spec)
    if req.intent in ("unsupported", "clarify"):
        return {"status": req.intent, "spec": spec,
                "message": req.unsupported_reason or req.clarification_question}

    previews, provs = [], []
    for ch in req.charts:
        p = _chart_plan(ch, req)
        result, prov = query.execute(p, c)
        previews.append({"chart": ch.model_dump(mode="json"), "rows": result["rows"][:30], "row_count": result["row_count"]})
        provs.append(prov)
    summary = {"charts": len(previews), "rows_returned": sum(p["row_count"] for p in previews),
               "empty_charts": [p["chart"]["title"] for p in previews if not p["row_count"]],
               "period": provs[0]["source_period"] if provs else None,
               "filters": [f.model_dump() for f in req.filters]}
    try:
        combined = {"rows": [{"chart": p["chart"]["title"], "data": p["rows"][:8]} for p in previews]}
        narrative = llm.narrate(body.request, _chart_plan(req.charts[0], req), combined, provs[0])
    except Exception as e:
        narrative = {"narrative": "Narrative unavailable; review the data preview.", "note": type(e).__name__}
    limitation = None
    if summary["empty_charts"]:
        limitation = f"No data for: {summary['empty_charts']}. The request may fall outside {c.data_start}..{c.data_end}."

    # Draft (unpublished) dashboard in Superset via REST API
    draft_id = uuid.uuid4().hex[:8]
    superset_info = {}
    try:
        from superset_api import Superset
        ss = Superset(os.getenv("SUPERSET_URL", "http://superset:8088"))
        ds = ss.find_dataset("analytics", "trips")
        dash = ss.post("/api/v1/dashboard/", {"dashboard_title": f"[DRAFT] {req.title}",
                                               "slug": f"ai-draft-{draft_id}", "published": False})
        chart_ids = [ss.create_chart(ch.title, ds["id"], _superset_form(ch, req, c), [dash["id"]],
                                     description=f"AI draft {draft_id}: {req.explanation}") for ch in req.charts]
        rows = [[("chart", (cid, ch.title), 6 if len(req.charts) > 1 else 12, 50)]
                for cid, ch in zip(chart_ids, req.charts)]
        from superset_api import layout
        ss.put(f"/api/v1/dashboard/{dash['id']}", {"position_json": json.dumps(layout(
            [[("markdown", f"### {req.title}\n{narrative.get('narrative', '')}\n\n*AI-generated DRAFT. "
               f"Metrics: {', '.join(req.metrics)}. Source: analytics.trips.*", 12, 30)]] + rows))})
        public = os.getenv("SUPERSET_PUBLIC_URL", "http://localhost:8088")
        superset_info = {"dashboard_id": dash["id"], "chart_ids": chart_ids, "published": False,
                         "url": f"{public}/superset/dashboard/ai-draft-{draft_id}/"}
    except Exception as e:
        superset_info = {"error": f"Draft not created in Superset: {type(e).__name__}: {str(e)[:200]}"}
    DRAFTS[draft_id] = {"spec": spec, "superset": superset_info, "title": req.title}
    audit("report_draft_created", draft_id=draft_id, superset=superset_info)
    return {"status": "draft", "draft_id": draft_id, "spec": spec, "preview": previews, "data_summary": summary,
            "narrative": narrative, "limitation": limitation, "superset": superset_info, "provenance": provs,
            "next_step": "Review the spec, preview and draft dashboard. Publishing requires confirm=true."}


@app.post("/api/report/publish")
def report_publish(body: PublishIn):
    d = DRAFTS.get(body.draft_id)
    if not d:
        raise HTTPException(404, "Unknown draft id")
    if not body.confirm:
        audit("publish_blocked", draft_id=body.draft_id, reason="no explicit confirmation")
        return {"status": "blocked", "message": "Publishing needs explicit confirmation (confirm=true)."}
    s = d["superset"]
    if "dashboard_id" not in s:
        return {"status": "error", "message": "No Superset draft exists for this id."}
    from superset_api import Superset
    ss = Superset(os.getenv("SUPERSET_URL", "http://superset:8088"))
    existing = [x for x in ss.get("/api/v1/dashboard/", params={"q": "(page_size:100)"})["result"]
                if x["dashboard_title"] == d["title"] and x["id"] != s["dashboard_id"]]
    if existing and not body.replace_existing:
        return {"status": "blocked", "message": f"A dashboard titled '{d['title']}' already exists. "
                "Set replace_existing=true to replace it.", "existing_ids": [x["id"] for x in existing]}
    for x in existing:
        ss.delete(f"/api/v1/dashboard/{x['id']}")
    ss.put(f"/api/v1/dashboard/{s['dashboard_id']}", {"dashboard_title": d["title"], "published": True})
    s["published"] = True
    audit("report_published", draft_id=body.draft_id, dashboard_id=s["dashboard_id"],
          replaced=[x["id"] for x in existing])
    return {"status": "published", "dashboard_id": s["dashboard_id"], "url": s.get("url"),
            "replaced": [x["id"] for x in existing]}
