"""Compensation insights: band health, pay structure, and like-for-like pay equity.

Each view resolves the filtered as-of population once (the same rows as the directory and
drill-downs) and summarizes it in Python.
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from . import models as m
from .auth import Actor
from .core import Country, Db, Strict, require, response
from .money import paise, percentile, ratio, share, total
from .organization import grade_levels, lock_organization, reference_labels
from .population import COMPARED, Filters, as_of_day, band_lookup, require_active_population, resolve

# Compa-ratio histogram: 5% buckets from 0.70 to 1.40, plus open-ended tails.
COMPA_EDGES = [Decimal("0.70") + Decimal("0.05") * i for i in range(15)]
PERCENTILES = (("p10", ".1"), ("p25", ".25"), ("median", ".5"), ("p75", ".75"), ("p90", ".9"))
# Dimensions stored on the assignment; additional fields (e.g. Office) are discovered from the data.
DIMENSION_COLUMNS = {"country": "country", "department": "department_id", "job_title": "job_title_id"}
MAX_FIELD_VALUES = 100  # Additional fields with more distinct values make poor groupings.
WIDE_SPREAD_CELLS = 8


# --- Request shapes ------------------------------------------------------------------------------


class Insight(Strict):
    as_of: date | None = None
    filters: Filters = Field(default_factory=Filters)
    measure: Literal["base", "ctc"] = "base"
    expected_data_revision: int | None = Field(default=None, ge=0)


class PayStructureQuery(Insight):
    country: Country | None = None  # Defaults to the country with the most employees.


class PayEquityQuery(Insight):
    dimension: str = Field(default="department", max_length=120)  # Or an additional field name.


# --- Response shapes -----------------------------------------------------------------------------


class BandCell(BaseModel):
    grade_id: str
    grade: str
    country: str
    headcount: int
    below: int
    within: int
    above: int
    average_compa_ratio: str


class CompaBucket(BaseModel):
    min: str | None
    max: str | None
    count: int


class BandHealth(BaseModel):
    data_revision: int
    as_of: date
    headcount: int
    compared: int
    unassigned: int
    unavailable: int
    below: int
    within: int
    above: int
    average_compa_ratio: str | None
    cost_to_minimum: str
    cost_to_minimum_share: str | None
    excess_over_maximum: str
    cells: list[BandCell]
    compa_distribution: list[CompaBucket]


class BandRange(BaseModel):
    minimum: str
    midpoint: str
    maximum: str


class GradeStructure(BaseModel):
    grade_id: str
    grade: str
    headcount: int
    p10: str
    p25: str
    median: str
    p75: str
    p90: str
    band: BandRange | None
    mix: dict[str, str | None]
    step_up: str | None
    overlaps_next: bool


class PayStructure(BaseModel):
    data_revision: int
    as_of: date
    measure: str
    country: str
    countries: list[str]
    grades: list[GradeStructure]


class EquityGroup(BaseModel):
    key: str
    label: str
    headcount: int
    index: str
    p25: str
    p75: str


class SpreadCell(BaseModel):
    grade: str
    country: str
    headcount: int
    p10: str
    p90: str
    spread: str | None


class PayEquity(BaseModel):
    data_revision: int
    as_of: date
    measure: str
    dimension: str
    dimensions: list[str]
    groups: list[EquityGroup]
    widest_spreads: list[SpreadCell]


def _population(db, request, *, include_custom_fields=False):
    """Returns (data revision, as-of date, resolved population rows)."""
    revision = lock_organization(db, request.expected_data_revision, read=True)["data_revision"]
    day = as_of_day(request.as_of)
    return (
        revision,
        day,
        resolve(db, day, request.filters, request.measure, include_custom_fields=include_custom_fields),
    )


# --- Band health ---------------------------------------------------------------------------------


def analyze_band_health(db, request):
    """How pay sits against salary bands, what closing the gaps costs, and where the gaps are."""
    revision, day, rows = _population(db, request)
    labels, levels = reference_labels(db), grade_levels(db)
    compared = [row for row in rows if row["band_position"] in COMPARED]
    below = [row for row in compared if row["band_position"] == "below"]
    above = [row for row in compared if row["band_position"] == "above"]
    compared_pay = total(row["annualized"][row["band_range"]["comparison_basis"]] for row in compared)
    cost_to_minimum = total(row["band_gap"] for row in below)

    cells = defaultdict(list)
    for row in compared:
        cells[(row["grade_id"], row["country"])].append(row)
    counts = [0] * (len(COMPA_EDGES) + 1)
    for row in compared:
        counts[sum(row["compa_ratio"] >= edge for edge in COMPA_EDGES)] += 1
    edges = [None, *COMPA_EDGES, None]

    return {
        "data_revision": revision,
        "as_of": day,
        "headcount": len(rows),
        "compared": len(compared),
        "unassigned": sum(row["band_position"] == "unassigned" for row in rows),
        "unavailable": sum(row["band_position"] == "unavailable" for row in rows),
        **{position: sum(row["band_position"] == position for row in compared) for position in COMPARED},
        "average_compa_ratio": share(total(row["compa_ratio"] for row in compared), len(compared)),
        "cost_to_minimum": cost_to_minimum,
        "cost_to_minimum_share": share(cost_to_minimum, compared_pay),
        "excess_over_maximum": total(row["band_gap"] for row in above),
        "cells": sorted(
            (
                {
                    "grade_id": grade,
                    "grade": labels.get(grade, grade),
                    "country": country,
                    "headcount": len(members),
                    **{position: sum(r["band_position"] == position for r in members) for position in COMPARED},
                    "average_compa_ratio": share(total(r["compa_ratio"] for r in members), len(members)),
                }
                for (grade, country), members in cells.items()
            ),
            key=lambda cell: (levels.get(cell["grade_id"], 0), cell["grade"], cell["country"]),
        ),
        "compa_distribution": [{"min": edges[i], "max": edges[i + 1], "count": n} for i, n in enumerate(counts)],
    }


# --- Pay structure -------------------------------------------------------------------------------


def analyze_pay_structure(db, request):
    """For one country: each grade's pay range against its band, step-ups, overlap and pay mix."""
    revision, day, rows = _population(db, request)
    rows = [row for row in rows if row["amount_inr"] is not None]
    countries = defaultdict(int)
    for row in rows:
        countries[row["country"]] += 1
    require(countries, "NO_EMPLOYEES", "No employees with a salary match these filters.", 404)
    country = request.country or max(countries, key=countries.get)
    require(country in countries, "INVALID_COUNTRY", "No employees with a salary in that country.")
    labels = reference_labels(db)
    bands = band_lookup(db, day)
    levels = grade_levels(db)

    by_grade = defaultdict(list)
    for row in rows:
        if row["country"] == country:
            by_grade[row["grade_id"]].append(row)
    grades_by_level = defaultdict(list)
    pay_by_level = defaultdict(list)
    for grade, members in by_grade.items():
        values = sorted(row["amount_inr"] for row in members)
        ctc = total(row["annualized"]["ctc"] for row in members)
        band = bands.get((country, grade, None))
        level = levels[grade]
        pay_by_level[level].extend(values)
        grades_by_level[level].append(
            {
                "grade_id": grade,
                "grade": labels.get(grade, grade),
                "headcount": len(members),
                **{name: percentile(values, p) for name, p in PERCENTILES},
                "band": {key: band[key] for key in ("minimum", "midpoint", "maximum")}
                if band and band["comparison_basis"] == request.measure
                else None,
                "mix": {key: share(total(row["annualized"][key] for row in members), ctc) for key in m.COMPONENTS},
                "step_up": None,
                "overlaps_next": False,
            }
        )
    # Compare each grade to the pay of employees at the adjacent distinct level.
    ordered_levels = sorted(grades_by_level)
    for lower, higher in zip(ordered_levels, ordered_levels[1:], strict=False):
        lower_median = percentile(pay_by_level[lower], ".5")
        higher_p25 = percentile(pay_by_level[higher], ".25")
        for grade in grades_by_level[higher]:
            grade["step_up"] = ratio(grade["median"] / lower_median - 1)
        for grade in grades_by_level[lower]:
            grade["overlaps_next"] = grade["p75"] > higher_p25
    return {
        "data_revision": revision,
        "as_of": day,
        "measure": request.measure,
        "country": country,
        "countries": sorted(countries),
        "grades": [
            {**grade, **{name: paise(grade[name]) for name, _ in PERCENTILES}}
            for level in ordered_levels
            for grade in sorted(grades_by_level[level], key=lambda grade: grade["grade"])
        ],
    }


# --- Pay equity ----------------------------------------------------------------------------------


def analyze_pay_equity(db, request):
    """Pay relative to peers at the same grade and country, grouped by a dimension.

    A group's index is the median of its members' pay divided by their peer-group median, minus
    one: +0.05 means the group is typically paid 5% more than comparable colleagues.
    """
    revision, day, rows = _population(db, request, include_custom_fields=True)
    rows = [row for row in rows if row["amount_inr"] is not None]
    fields = _groupable_fields(rows)
    dimension = request.dimension
    require(
        dimension in DIMENSION_COLUMNS or dimension in fields, "INVALID_DIMENSION", "Choose a dimension to compare."
    )
    labels = reference_labels(db)
    column = DIMENSION_COLUMNS.get(dimension)

    def group_of(row):
        return row[column] if column else row["custom_fields"].get(dimension, "Not set")

    def peers_of(row):  # Comparing countries compares like grades across countries.
        return row["grade_id"] if dimension == "country" else (row["grade_id"], row["country"])

    peers = defaultdict(list)
    for row in rows:
        peers[peers_of(row)].append(row["amount_inr"])
    peer_median = {key: percentile(sorted(values), ".5") for key, values in peers.items()}

    ratios = defaultdict(list)
    for row in rows:
        ratios[group_of(row)].append(row["amount_inr"] / peer_median[peers_of(row)])
    groups = []
    for key, values in ratios.items():
        values.sort()
        groups.append(
            {
                "key": key,
                "label": labels.get(key, key),
                "headcount": len(values),
                "index": ratio(percentile(values, ".5") - 1),
                "p25": ratio(percentile(values, ".25") - 1),
                "p75": ratio(percentile(values, ".75") - 1),
            }
        )

    cells = defaultdict(list)
    for row in rows:
        cells[(row["grade_id"], row["country"])].append(row["amount_inr"])
    spreads = []
    for (grade, country), values in cells.items():
        values.sort()
        low, high = percentile(values, ".1"), percentile(values, ".9")
        spreads.append(
            {
                "grade": labels.get(grade, grade),
                "country": country,
                "headcount": len(values),
                "p10": paise(low),
                "p90": paise(high),
                "spread": share(high, low),
            }
        )
    spreads.sort(key=lambda cell: cell["spread"] or 0, reverse=True)
    return {
        "data_revision": revision,
        "as_of": day,
        "measure": request.measure,
        "dimension": dimension,
        "dimensions": [*DIMENSION_COLUMNS, *fields],
        "groups": sorted(groups, key=lambda group: group["index"]),
        "widest_spreads": spreads[:WIDE_SPREAD_CELLS],
    }


def _groupable_fields(rows):
    """Additional fields with a manageable number of distinct values, such as Office."""
    values = defaultdict(set)
    for row in rows:
        for name, value in row["custom_fields"].items():
            values[name].add(value)
    return sorted(name for name, distinct in values.items() if len(distinct) <= MAX_FIELD_VALUES)


# --- Endpoints -----------------------------------------------------------------------------------

router = APIRouter()


@router.post("/analytics/band-health", response_model=BandHealth)
def band_health(body: Insight, db: Db, actor: Actor):
    require_active_population(body.filters)
    return response(analyze_band_health(db, body))


@router.post("/analytics/pay-structure", response_model=PayStructure)
def pay_structure(body: PayStructureQuery, db: Db, actor: Actor):
    require_active_population(body.filters)
    return response(analyze_pay_structure(db, body))


@router.post("/analytics/pay-equity", response_model=PayEquity)
def pay_equity(body: PayEquityQuery, db: Db, actor: Actor):
    require_active_population(body.filters)
    return response(analyze_pay_equity(db, body))
