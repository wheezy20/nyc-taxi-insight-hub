"""
Semantic catalogue the assistant is grounded on. Everything the LLM may reference is listed here;
everything else is rejected by validation (schemas.py).

Source of truth for metric formulas: analytics.metric_catalogue (built by dbt from the governed seed).
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from datetime import date

import psycopg2
import psycopg2.extras

# business name -> column in analytics.trips (the ONLY table the assistant can query)
DIMENSIONS = {
    "date": "pickup_date", "week": "pickup_week", "month": "pickup_month",
    "hour": "pickup_hour", "day_of_week": "day_name", "day_type": "day_type", "day_part": "day_part",
    "pickup_borough": "pickup_borough", "pickup_zone": "pickup_zone",
    "dropoff_borough": "dropoff_borough", "dropoff_zone": "dropoff_zone", "route": "route",
    "payment_type": "payment_type_name", "rate_code": "rate_code_name", "vendor": "vendor_name",
    "fare_band": "fare_band", "distance_band": "distance_band", "area_group": "pickup_area_group",
    "airport_trip": "is_airport_trip",
}
TIME_DIMENSIONS = {"date", "week", "month"}
FILTER_FIELDS = {k: v for k, v in DIMENSIONS.items() if k not in TIME_DIMENSIONS | {"hour"}}
FILTER_FIELDS["hour"] = "pickup_hour"
ALLOWED_TABLE = "analytics.trips"

# Things the data cannot answer (exam: do not claim without a defensible external source)
UNSUPPORTED_TOPICS = {
    "driver earnings": "Trip records do not identify drivers or their costs.",
    "driver pay": "Trip records do not identify drivers or their costs.",
    "drivers earn": "Trip records do not identify drivers, shifts or costs, so driver earnings cannot be measured.",
    "driver income": "Trip records do not identify drivers or their costs.",
    "per shift": "Trip records do not identify drivers or shifts.",
    "waiting": "Records start when the meter starts; passenger waiting time is not captured.",
    "cancel": "Cancelled hails never generate a trip record.",
    "wait time": "Records start when the meter starts; passenger waiting time is not captured.",
    "cancellation": "Cancelled hails never generate a trip record.",
    "profit": "No cost data (fuel, medallion, insurance) is available, so profitability cannot be measured.",
    "rider": "Records contain no rider identity.",
    "passenger identity": "Records contain no rider identity.",
    "emissions measured": "Only a distance-based CO2 ESTIMATE exists (est_co2_kg); actual emissions are not measured.",
    "uber": "Only yellow taxi trips are loaded; FHV/Uber/Lyft data is not in this warehouse.",
    "lyft": "Only yellow taxi trips are loaded; FHV/Uber/Lyft data is not in this warehouse.",
    "weather": "No weather data is loaded.",
}


@dataclass
class Catalogue:
    metrics: dict = field(default_factory=dict)          # name -> row from metric_catalogue
    values: dict = field(default_factory=dict)           # filter field -> allowed values
    data_start: date | None = None
    data_end: date | None = None
    last_refreshed: str | None = None
    latest_source_month: str | None = None
    loaded_at: float = 0.0

    def months(self) -> list[str]:
        out, y, m = [], self.data_start.year, self.data_start.month
        while (y, m) <= (self.data_end.year, self.data_end.month):
            out.append(f"{y:04d}-{m:02d}")
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        return out

    def prompt_block(self, detailed: bool = True) -> str:
        lines = ["METRICS (use these names exactly):"]
        for n, r in self.metrics.items():
            lines.append(f"- {n}: {r['label']}. {r['description'] if detailed else ''} Filters: {r['filters']}."
                         if detailed else f"- {n}: {r['label']}")
        lines.append("DIMENSIONS (group_by): " + ", ".join(DIMENSIONS))
        lines.append("FILTER FIELDS: " + ", ".join(FILTER_FIELDS))
        if detailed:
            for f in ("pickup_borough", "day_type", "day_part", "payment_type", "area_group", "fare_band"):
                lines.append(f"  {f} values: {self.values.get(f, [])}")
            lines.append("  zone filters take TLC zone names, e.g. 'JFK Airport', 'Midtown Center'.")
        lines.append(f"DATA AVAILABLE: {self.data_start} to {self.data_end} (months {', '.join(self.months())}). "
                     f"'This month' means {self.months()[-1]}; 'last month' means {self.months()[-2]}.")
        return "\n".join(lines)


_cache: Catalogue | None = None


def connect():
    """Read-only AI service account. Role-level settings also enforce read-only + 10s timeout."""
    conn = psycopg2.connect(host=os.getenv("PGHOST", "postgres"), dbname="warehouse", user="ai_reader",
                            password=os.environ.get("AI_READER_PASSWORD", "change_me_ai"),
                            options=f"-c statement_timeout={os.getenv('AI_QUERY_TIMEOUT_MS', '10000')} "
                                    f"-c default_transaction_read_only=on")
    conn.set_session(readonly=True, autocommit=True)
    return conn


def load(force: bool = False) -> Catalogue:
    global _cache
    if _cache and not force and time.time() - _cache.loaded_at < 600:
        return _cache
    c = Catalogue(loaded_at=time.time())
    with connect() as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("select * from analytics.metric_catalogue order by metric_name")
        c.metrics = {r["metric_name"]: dict(r) for r in cur.fetchall()}
        cur.execute("select * from analytics.data_freshness")
        f = cur.fetchone()
        c.data_start, c.data_end = f["data_start_date"], f["data_end_date"]
        c.last_refreshed = str(f["last_refreshed_at"])
        c.latest_source_month = str(f["latest_source_month"])
        for name, col in FILTER_FIELDS.items():
            if name in ("pickup_zone", "dropoff_zone", "route", "hour", "airport_trip"):
                continue
            cur.execute(f"select distinct {col} as v from analytics.trips where {col} is not null order by 1")
            c.values[name] = [r["v"] for r in cur.fetchall()]
        cur.execute("select distinct pickup_zone as v from analytics.trips")
        zones = sorted(r["v"] for r in cur.fetchall())
        c.values["pickup_zone"] = c.values["dropoff_zone"] = zones
        c.values["airport_trip"] = [True, False]
        c.values["hour"] = list(range(24))
    _cache = c
    return c
