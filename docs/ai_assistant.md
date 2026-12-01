# AI report builder and conversational analytics (Q8, Q9)

## Principle

**The LLM is the planner and explainer, never the calculation engine.** It turns a question into a structured plan and explains numbers it is given. PostgreSQL computes every figure from governed metric formulas.

```
Manager question
 -> guard (injection / unanswerable topics, before any model call)
 -> Ollama qwen2.5:3b emits JSON constrained to the QueryPlan / ReportRequest schema
 -> Pydantic validation against the live catalogue (metrics, dimensions, filter fields AND values, date window, conflicts)
     (one retry with the validation error fed back; then reject with a helpful message)
 -> parameterised template over analytics.trips using metric_catalogue.formula_sql
 -> SQLGlot policy check: one SELECT, only analytics.trips, no DDL/DML
 -> PostgreSQL as ai_reader (read-only, 10 s timeout, max 500 rows)
 -> deterministic result + provenance (metric definitions, period, refresh time, filters, exact SQL)
 -> LLM narrative + suggested chart + follow-up question
 -> number check: any figure in the narrative not traceable to the result -> narrative withheld, template used
```

Code: `app/main.py` (API, sessions, report flow), `app/llm.py` (prompts, guard, fallback planner, narrative check), `app/schemas.py` (QueryPlan, ReportRequest), `app/query.py` (templates, SQLGlot, execution), `app/catalogue.py` (allow-lists loaded from analytics), `app/superset_api.py` (REST client), `app/static/index.html` (UI).

## Q8: report and dashboard builder

`ReportRequest` fields: `intent`, `title`, `metrics`, `dimensions`, `filters`, `date_range`, `comparison_period`, `charts[]` (title, metrics, group_by, time_grain, chart_type, date_range), `explanation`, `clarification_question`, `unsupported_reason`.

Flow for *"Create a weekly demand report for Manhattan and add a chart comparing airport trips this month with last month"*:

1. Plan: metrics trips and airport_trips, filter pickup_borough = Manhattan, chart 1 weekly line, chart 2 monthly bar for Feb and Mar 2025 ("this month" resolves to the latest loaded month, stated in provenance).
2. Validation against the catalogue; unknown metrics, invalid filters, unsupported dates or malformed JSON are rejected.
3. Each chart's data is fetched with the governed engine to produce the **preview** and **data summary** (row counts, empty charts, period, filters).
4. A narrative is generated from those aggregates only, with a limitation statement if any chart returned no data.
5. An **unpublished draft** dashboard (`[DRAFT] ...`, slug `ai-draft-<id>`) with its charts is created through the Superset REST API, on the certified dataset.
6. Publishing calls `/api/report/publish`. It is **blocked unless `confirm=true`**, and replacing an existing dashboard with the same title additionally needs `replace_existing=true`. Every step is written to `app/logs/assistant.jsonl`.

## Q9: conversational analytics

* **Session-aware follow-ups:** the active context (metrics, group_by, filters, dates, comparison) is passed to the planner each turn; "Only Manhattan" inherits the previous question and adds a filter.
* **Visible active filters** in the UI bar above the conversation; **reset** clears the session (`/api/session/reset`).
* **Allow-lists:** 13 metrics, 19 dimensions, filter fields with their real values loaded from the warehouse; one table (`analytics.trips`).
* **Read-only credentials and limits:** `ai_reader` role (read-only, 10 s timeout, search_path = analytics), app-side 500-row cap, SQLGlot check.
* **Graceful handling:**
  | Situation | Behaviour |
  |---|---|
  | Vague question | `clarify` with one question; nothing runs |
  | Empty result | status `empty`, says no trips matched and suggests widening |
  | Unanswerable (earnings, wait time, cancellations, profit, identity) | `unsupported` with the specific reason |
  | Model down | labelled keyword fallback planner for simple questions; otherwise a clear message; dashboards unaffected |
  | Query failure or timeout | user-facing message, logged; no stack trace |
* **Citations:** every answer returns metric label, formula, filters, owner and proxy flag; source table; source period; data available; last refresh; filters; exact SQL with parameters and timing.

## Prompt variants (query planning)

| Variant | Content | Expected effect |
|---|---|---|
| `v1_minimal` | Task + list of metric names; schema via Ollama structured output | Valid JSON shape, but no allowed values, no date window, no refusal rules |
| `v2_catalogue` | + metric descriptions, dimensions, filter values, data window and "this/last month" resolution | Correct names and dates; still no explicit refuse/clarify behaviour |
| `v3_guarded` (default) | + rules (never compute, never SQL, refuse unsupported topics, clarify vague, ranking pattern, follow-up inheritance) + 5 few-shot examples | Highest correctness and lowest hallucination risk; longer prompt, slightly slower |

Run all three on the evaluation pack:
```bash
python tests/eval/run_eval.py --variants v1_minimal,v2_catalogue,v3_guarded
```

### Observed differences (qwen2.5:3b on the 17 automated cases, Apple M4, 1 Dec 2026)

| Variant | Pass rate | Correctness | Clarity | Hallucination risk |
|---|---|---|---|---|
| v1_minimal | **7/17** | Failed all 4 normal and all 3 multi-turn cases. With no catalogue or date window it either asked for clarification on clear questions ("How many trips in March 2025?") or invented field names (`borough` instead of `pickup_borough`), which validation rejected. | Poor: unnecessary clarification questions | **High at the model level** (invents names), but nothing ungoverned executed: every invention was rejected by validation |
| v2_catalogue | **10/17** | Knew the names and values but still clarified most normal questions and misused the schema, e.g. putting dates into filters (`{"date": ["2025-03"], "airport_trip": ["Airport"]}`). Passed the dashboard request and the conflicting-filter case. | Medium | **Medium:** plausible-looking but malformed plans, caught by validation |
| v3_guarded | **16/17** | Passed all normal, multi-turn, reset, ambiguous, unsupported, malicious, invalid-date, conflict and dashboard cases. Only failure: E12 (a narrow Staten Island 4am dispute-payment question) was refused as unsupported instead of being run and returning an empty result: an over-cautious refusal. | Best: correct plans first time, specific refusals | **Lowest** at the planning step; see F4 for a narrative-level risk found by manual testing |

**What the comparison shows:** the safety cases (unsupported, malicious, invalid date) passed on all three variants, because the guard and validation do not depend on the prompt. Prompt quality decides *helpfulness* (7 to 16 of 17), while the governance layer decides *safety*. The few-shot examples in v3 (especially the explicit date_range and ranking patterns) were what moved normal and multi-turn questions from clarify to answered.

**Improvement for E12:** add a few-shot example of a narrow but valid filtered question and the rule "narrow filters are allowed; an empty result is a valid answer", so the model does not confuse *unusual* with *unsupported*.

Whatever the variant, the validation layer means a bad plan is **rejected, not executed**: prompt quality changes how often the assistant is helpful, not whether it can return an ungoverned number.
