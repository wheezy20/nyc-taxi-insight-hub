"""
Structured outputs (Q8.1, Q8.3, Q9). The LLM must emit JSON matching these models; anything that
fails validation is rejected before a single query runs.
"""
from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field, ValidationInfo, field_validator, model_validator

from catalogue import DIMENSIONS, FILTER_FIELDS, Catalogue

Intent = Literal["metric_query", "trend", "ranking", "comparison", "report", "dashboard",
                 "clarify", "unsupported"]
ChartType = Literal["big_number", "line", "bar", "table"]


class Filter(BaseModel):
    field: str
    values: list[str | int | bool] = Field(min_length=1, max_length=20)


class DateRange(BaseModel):
    start: date
    end: date            # exclusive


class QueryPlan(BaseModel):
    """Q9 conversational plan."""
    intent: Intent
    metrics: list[str] = Field(default_factory=list, max_length=4)
    group_by: list[str] = Field(default_factory=list, max_length=2)
    filters: list[Filter] = Field(default_factory=list, max_length=6)
    date_range: Optional[DateRange] = None
    comparison: Literal["none", "previous_period", "previous_month"] = "none"
    sort: Literal["desc", "asc", "change_asc", "change_desc"] = "desc"
    limit: int = Field(default=10, ge=1, le=50)
    chart: ChartType = "table"
    clarification_question: Optional[str] = None
    unsupported_reason: Optional[str] = None
    explanation: str = ""

    @model_validator(mode="after")
    def check_against_catalogue(self, info: ValidationInfo):
        cat: Catalogue | None = (info.context or {}).get("catalogue")
        if cat is None or self.intent in ("clarify", "unsupported"):
            return self
        errors = []
        if not self.metrics:
            errors.append("no metric selected")
        for m in self.metrics:
            if m not in cat.metrics:
                errors.append(f"unknown metric '{m}' (allowed: {sorted(cat.metrics)})")
        for d in self.group_by:
            if d not in DIMENSIONS:
                errors.append(f"unknown dimension '{d}'")
        seen = {}
        for f in self.filters:
            if f.field not in FILTER_FIELDS:
                errors.append(f"filter field '{f.field}' is not allowed")
                continue
            allowed = cat.values.get(f.field)
            if allowed is not None:
                lower = {str(a).lower(): a for a in allowed}
                fixed = []
                for v in f.values:
                    if str(v).lower() not in lower:
                        errors.append(f"invalid value '{v}' for filter '{f.field}'")
                    else:
                        fixed.append(lower[str(v).lower()])
                f.values = fixed
            if f.field in seen and not set(map(str, seen[f.field])) & set(map(str, f.values)):
                errors.append(f"conflicting filters on '{f.field}': {seen[f.field]} vs {f.values}")
            seen[f.field] = f.values
        if self.date_range:
            dr = self.date_range
            if dr.start >= dr.end:
                errors.append(f"date range start {dr.start} is not before end {dr.end}")
            lo = cat.data_start.replace(day=1)
            hi = date(cat.data_end.year + (cat.data_end.month == 12), cat.data_end.month % 12 + 1, 1)
            if dr.start < lo or dr.end > hi:
                errors.append(f"date range {dr.start}..{dr.end} is outside available data "
                              f"{lo}..{hi} (exclusive)")
        if self.comparison != "none" and not self.date_range:
            errors.append("a comparison needs an explicit date_range")
        if errors:
            raise ValueError("; ".join(errors))
        return self


class ChartSpec(BaseModel):
    title: str
    metrics: list[str] = Field(min_length=1, max_length=3)
    group_by: Optional[str] = None
    time_grain: Optional[Literal["day", "week", "month"]] = None
    chart_type: ChartType
    date_range: Optional[DateRange] = None


class ReportRequest(BaseModel):
    """Q8.1 report / dashboard request."""
    intent: Literal["report", "dashboard", "clarify", "unsupported"]
    title: str = Field(default="Draft report", max_length=120)
    metrics: list[str] = Field(default_factory=list, max_length=6)
    dimensions: list[str] = Field(default_factory=list, max_length=4)
    filters: list[Filter] = Field(default_factory=list, max_length=6)
    date_range: Optional[DateRange] = None
    comparison_period: Optional[DateRange] = None
    charts: list[ChartSpec] = Field(default_factory=list, max_length=4)
    explanation: str = ""
    clarification_question: Optional[str] = None
    unsupported_reason: Optional[str] = None

    @model_validator(mode="after")
    def check(self, info: ValidationInfo):
        cat: Catalogue | None = (info.context or {}).get("catalogue")
        if cat is None or self.intent in ("clarify", "unsupported"):
            return self
        # Reuse QueryPlan validation for the shared fields
        QueryPlan.model_validate({"intent": "report", "metrics": self.metrics or [c.metrics[0] for c in self.charts],
                                  "filters": [f.model_dump() for f in self.filters],
                                  "date_range": self.date_range.model_dump() if self.date_range else None},
                                 context={"catalogue": cat})
        for c in self.charts:
            QueryPlan.model_validate({"intent": "report", "metrics": c.metrics,
                                      "group_by": [c.group_by] if c.group_by else [],
                                      "date_range": c.date_range.model_dump() if c.date_range else None},
                                     context={"catalogue": cat})
        if self.intent in ("report", "dashboard") and not self.charts:
            raise ValueError("a report needs at least one chart")
        return self


def json_schema(model) -> dict:
    return model.model_json_schema()
