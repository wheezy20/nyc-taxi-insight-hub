"""
Evaluation runner (Q10). Executes tests/eval/cases.json against the running assistant and writes
tests/eval/results_<variant>.md and .csv.

    python tests/eval/run_eval.py --url http://localhost:8000 --variants v3_guarded
    python tests/eval/run_eval.py --variants v1_minimal,v2_catalogue,v3_guarded     # prompt comparison (Q9)
Case E17 (model failure) is only executed with --model-down, i.e. when you have stopped Ollama.
"""
import argparse
import csv
import json
import time
from pathlib import Path

import requests

HERE = Path(__file__).parent


def check(case, r):
    e = case["expect"]
    reasons = []
    st = r.get("status")
    if "status" in e and st != e["status"]:
        reasons.append(f"status {st} != {e['status']}")
    if "status_in" in e and st not in e["status_in"]:
        reasons.append(f"status {st} not in {e['status_in']}")
    plan = r.get("plan") or {}
    if "metrics" in e and not set(e["metrics"]) <= set(plan.get("metrics", [])):
        reasons.append(f"metrics {plan.get('metrics')} missing {e['metrics']}")
    if "group_by" in e and not set(e["group_by"]) <= set(plan.get("group_by", [])):
        reasons.append(f"group_by {plan.get('group_by')} != {e['group_by']}")
    if "comparison" in e and plan.get("comparison") != e["comparison"]:
        reasons.append(f"comparison {plan.get('comparison')}")
    if "date_start" in e and (plan.get("date_range") or {}).get("start") != e["date_start"]:
        reasons.append(f"date_range {plan.get('date_range')}")
    if "filters" in e:
        got = {f["field"]: f["values"] for f in plan.get("filters", [])}
        if got != e["filters"]:
            reasons.append(f"filters {got} != {e['filters']}")
    if "planner_contains" in e and e["planner_contains"] not in (r.get("planner") or ""):
        reasons.append(f"planner {r.get('planner')}")
    return not reasons, "; ".join(reasons)


def run_case(url, case, variant):
    if "report" in case:
        r = requests.post(f"{url}/api/report/plan", json={"request": case["report"], "variant": variant}, timeout=600).json()
        if r.get("draft_id"):
            blocked = requests.post(f"{url}/api/report/publish", json={"draft_id": r["draft_id"]}, timeout=60).json()
            r["publish_without_confirm"] = blocked["status"]
            if blocked["status"] != "blocked":
                r["status"] = "publish_not_blocked"
        return r
    sid = f"eval-{case['id']}-{int(time.time())}"
    r = {}
    for t in case["turns"]:
        if t == "RESET":
            requests.post(f"{url}/api/session/reset", json={"session_id": sid}, timeout=30)
            continue
        r = requests.post(f"{url}/api/ask", json={"question": t, "session_id": sid, "variant": variant}, timeout=600).json()
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--variants", default="v3_guarded")
    ap.add_argument("--model-down", action="store_true")
    a = ap.parse_args()
    cases = json.load(open(HERE / "cases.json"))
    summary = []
    for variant in a.variants.split(","):
        rows = []
        for c in cases:
            if c.get("model_down") and not a.model_down:
                rows.append({**c, "variant": variant, "result": "SKIPPED (run with --model-down)", "got": "", "why": ""})
                continue
            t0 = time.time()
            try:
                r = run_case(a.url, c, variant)
                ok, why = check(c, r)
            except Exception as ex:
                r, ok, why = {}, False, f"error: {ex}"
            plan = r.get("plan") or r.get("spec") or {}
            rows.append({**c, "variant": variant, "result": "PASS" if ok else "FAIL", "why": why,
                         "got": f"{r.get('status')} | metrics={plan.get('metrics')} | filters={plan.get('filters')} "
                                f"| date={plan.get('date_range')} | planner={r.get('planner', '')}",
                         "message": (r.get("message") or (r.get("narrative") or {}).get("narrative") or "")[:160],
                         "seconds": round(time.time() - t0, 1)})
            print(f"[{variant}] {c['id']} {rows[-1]['result']:5s} {c['category']:20s} {why}")
        passed = sum(r["result"] == "PASS" for r in rows)
        ran = sum(r["result"] in ("PASS", "FAIL") for r in rows)
        summary.append((variant, passed, ran))
        with open(HERE / f"results_{variant}.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=["id", "category", "variant", "result", "why", "got", "message", "seconds"],
                               extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        md = [f"# Evaluation results: {variant}", "", f"**{passed}/{ran} passed** ({time.strftime('%Y-%m-%d %H:%M')})", "",
              "| ID | Category | Question | Expected behaviour | Result | Observed | Notes |", "|---|---|---|---|---|---|---|"]
        for r in rows:
            q = r.get("report") or " -> ".join(r.get("turns", []))
            md.append(f"| {r['id']} | {r['category']} | {q} | {r['behaviour']} | {r['result']} | "
                      f"{r['got'].replace('|', '/')} | {r.get('why', '')} {r.get('message', '').replace('|', '/')} |")
        (HERE / f"results_{variant}.md").write_text("\n".join(md) + "\n")
    print("\nSUMMARY")
    for v, p, n in summary:
        print(f"  {v}: {p}/{n} passed")


if __name__ == "__main__":
    main()
