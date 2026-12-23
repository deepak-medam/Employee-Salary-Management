"""Salary bands: effective-dated pay ranges per country and grade (optionally per job title),
how actual pay fits each band, and the endpoints that maintain them.
"""

from datetime import date
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from . import models as m
from .auth import Actor
from .core import (
    Amount,
    Code,
    Country,
    Db,
    Page,
    PageNumber,
    PageSize,
    Strict,
    fetch_one,
    insert_row,
    require,
    response,
)
from .money import decimal_amount, percentile, ratio
from .organization import (
    Dated,
    Version,
    active_reference,
    add_version,
    current_revision,
    grade_levels,
    lock_organization,
    mutation_response,
    reference_labels,
    version_history,
)
from .population import COMPARED, Filters, as_of_day, latest_versions, resolve

VERSION_FIELDS = ("id", "effective_date", "revision_no", "comparison_basis", "minimum", "midpoint", "maximum", "active")


# --- Request and response shapes -----------------------------------------------------------------


class BandValues(Strict):
    comparison_basis: Literal["base", "ctc"]
    minimum: Amount
    midpoint: Amount
    maximum: Amount
    active: bool = True


class BandCreate(Dated, BandValues):
    country: Country
    grade_id: Code
    job_title_id: Code | None = None


class BandVersionChange(Dated, BandValues):
    pass


class BandVersion(Version):
    band_id: str
    comparison_basis: str
    minimum: str
    midpoint: str
    maximum: str
    active: bool


class Band(BaseModel):
    id: str
    country: str
    grade_id: str
    job_title_id: str | None
    version: BandVersion | None
    data_revision: int | None = None


class BandVersionSummary(BaseModel):
    id: str
    effective_date: date
    revision_no: int
    comparison_basis: str
    minimum: str
    midpoint: str
    maximum: str
    active: bool


class BandMapCell(BaseModel):
    band_id: str | None  # None for employees whose grade and country have no band.
    grade_id: str
    grade: str
    country: str
    job_title_id: str | None
    job_title: str | None
    version: BandVersionSummary | None
    headcount: int
    below: int
    within: int
    above: int
    median_pay: str | None
    midpoint_gap: str | None  # Band midpoint relative to the members' median pay.


class BandMap(BaseModel):
    data_revision: int
    as_of: date
    cells: list[BandMapCell]


class BandPay(BaseModel):
    data_revision: int
    as_of: date
    band_id: str
    version: BandVersionSummary
    pays: list[str]
    without_pay: int


# --- Maintaining bands ---------------------------------------------------------------------------


def add_band_version(db, band, values, actor):
    amounts = {key: decimal_amount(values[key]) for key in ("minimum", "midpoint", "maximum")}
    require(
        0 < amounts["minimum"] < amounts["midpoint"] < amounts["maximum"],
        "INVALID_BAND",
        "Require 0 < min < mid < max.",
    )
    return add_version(db, m.band_versions, "band_id", band["id"], {**values, **amounts}, actor, "salary_band")


def add_band(db, values, actor):
    active_reference(db, m.countries, values["country"])
    active_reference(db, m.job_grades, values["grade_id"])
    if values.get("job_title_id"):
        active_reference(db, m.job_titles, values["job_title_id"])
    scope = {key: values.get(key) for key in ("country", "grade_id", "job_title_id")}
    require(
        db.execute(select(m.bands).filter_by(**scope)).first() is None,
        "DUPLICATE_BAND",
        "Band scope already exists.",
        409,
    )
    band = insert_row(db, m.bands, scope)
    return {**band, "version": add_band_version(db, band, values, actor)}


# --- How pay fits the bands ----------------------------------------------------------------------


def _band_versions(db, day, *conditions):
    """Each band with its version in effect on ``day`` (active or retired)."""
    versions = latest_versions(m.band_versions, "band_id", day)
    query = select(m.bands.c.grade_id, m.bands.c.country, m.bands.c.job_title_id, *versions.c).join(
        versions, versions.c.band_id == m.bands.c.id
    )
    return db.execute(query.where(*conditions)).mappings().all()


def _with_median(cell):
    pays = sorted(cell.pop("pays"))
    median_pay = percentile(pays, ".5")
    version = cell["version"]
    return {
        **cell,
        "median_pay": median_pay,
        "midpoint_gap": ratio(version["midpoint"] / median_pay - 1) if version and median_pay else None,
    }


def build_band_map(db, as_of=None):
    """Every band and every grade/country population without one, with how pay fits each band."""
    revision = current_revision(db)
    day = as_of_day(as_of)
    labels, levels = reference_labels(db), grade_levels(db)

    def cell(grade, country, title=None, band=None):
        return {
            "band_id": band and band["band_id"],
            "grade_id": grade,
            "grade": labels.get(grade, grade),
            "country": country,
            "job_title_id": title,
            "job_title": labels.get(title) if title else None,
            "version": {key: band[key] for key in VERSION_FIELDS} if band else None,
            "headcount": 0,
            **dict.fromkeys(COMPARED, 0),
            "pays": [],
        }

    cells, by_version, defaults = {}, {}, {}
    for band in _band_versions(db, day):
        cells[band["band_id"]] = by_version[band["id"]] = cell(
            band["grade_id"], band["country"], band["job_title_id"], band
        )
        if band["job_title_id"] is None:
            defaults[(band["grade_id"], band["country"])] = cells[band["band_id"]]

    for row in resolve(db, day, Filters(), "base"):
        scope = (row["grade_id"], row["country"])
        # Employees without an active band fall to the retired default band, or a band-less cell.
        target = by_version.get(row["band_version_id"]) or defaults.get(scope)
        if target is None:
            target = cells.setdefault(scope, cell(*scope))
        target["headcount"] += 1
        if row["band_position"] in COMPARED:
            target[row["band_position"]] += 1
        basis = target["version"]["comparison_basis"] if target["version"] else "base"
        if row["annualized"]:
            target["pays"].append(row["annualized"][basis])
    return {
        "data_revision": revision,
        "as_of": day,
        "cells": sorted(
            (_with_median(c) for c in cells.values()),
            key=lambda c: (levels.get(c["grade_id"], 0), c["grade"], c["country"], c["job_title"] or ""),
        ),
    }


def member_pay(db, band_id, as_of=None):
    """The sorted comparison pay of employees a band applies to, for trying out new ranges."""
    revision = current_revision(db)
    day = as_of_day(as_of)
    band = fetch_one(db, m.bands, band_id)
    versions = _band_versions(db, day, m.bands.c.id == band_id)
    require(versions, "BAND_NOT_EFFECTIVE", "The band has no version on this date.", 404)
    version = versions[0]
    rows = resolve(db, day, Filters(countries=[band["country"]], grade_ids=[band["grade_id"]]), "base")
    if band["job_title_id"]:
        # A role band takes priority over the grade's default band, so it applies to everyone in the
        # role, including those on the default band while it is retired.
        members = [row for row in rows if row["job_title_id"] == band["job_title_id"]]
    else:
        # A default band applies to everyone without a role band (no band at all while it is retired).
        members = [row for row in rows if row["band_version_id"] in (version["id"], None)]
    basis = version["comparison_basis"]
    return {
        "data_revision": revision,
        "as_of": day,
        "band_id": band_id,
        "version": {key: version[key] for key in VERSION_FIELDS},
        "pays": sorted(row["annualized"][basis] for row in members if row["annualized"]),
        "without_pay": sum(not row["annualized"] for row in members),
    }


# --- Endpoints -----------------------------------------------------------------------------------

router = APIRouter()


@router.get("/salary-bands", response_model=BandMap)
def bands(db: Db, actor: Actor, as_of: date | None = None):
    return response(build_band_map(db, as_of))


@router.get("/salary-bands/{key}/pay", response_model=BandPay)
def band_pay(key: str, db: Db, actor: Actor, as_of: date | None = None):
    return response(member_pay(db, key, as_of))


@router.post("/salary-bands", status_code=201, response_model=Band)
def create_band(body: BandCreate, db: Db, actor: Actor):
    lock_organization(db, body.expected_data_revision)
    return mutation_response(db, add_band(db, body.model_dump(), actor["id"]), 201)


@router.get("/salary-bands/{key}/versions", response_model=Page[BandVersion])
def band_history(key: str, db: Db, actor: Actor, page: PageNumber = 1, page_size: PageSize = 25):
    revision = current_revision(db)
    fetch_one(db, m.bands, key)
    history = version_history(db, m.band_versions, "band_id", key, page, page_size)
    return response({**history, "data_revision": revision})


@router.post("/salary-bands/{key}/versions", status_code=201, response_model=BandVersion)
def band_version(key: str, body: BandVersionChange, db: Db, actor: Actor):
    lock_organization(db, body.expected_data_revision)
    band = fetch_one(db, m.bands, key)
    return mutation_response(db, add_band_version(db, band, body.model_dump(), actor["id"]), 201)
