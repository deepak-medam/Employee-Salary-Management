"""Band health, pay structure and pay equity on a small hand-checkable population.

Grade 1 India pays 80k, 100k (Engineering) and 120k (Operations) base against a 90k-110k band;
a US Grade 1 employee earns 100k with no US band; a Grade 2 India employee earns 200k.
"""

from decimal import Decimal

import pytest
from support import api, employee_body


@pytest.fixture
def population(client, configured):
    refs, revision = configured
    grade2 = api(
        client,
        "POST",
        "/reference-data/job_grades",
        {"expected_data_revision": revision, "code": "G2", "name": "Grade 2"},
        201,
    )
    refs["G2"], revision = grade2["id"], grade2["data_revision"]
    for code, base, extra in [
        ("E1", "100000", {}),
        ("E2", "120000", {"department_id": refs["OPS"]}),
        ("E3", "80000", {}),
        ("E4", "100000", {"country": "US"}),
        ("E5", "200000", {"grade_id": refs["G2"]}),
    ]:
        body = {**employee_body(refs, revision, code=code, base=base), **extra}
        revision = api(client, "POST", "/employees", body, 201)["data_revision"]
    band = {
        "expected_data_revision": revision,
        "country": "IN",
        "grade_id": refs["G1"],
        "effective_date": "2024-01-01",
        "comparison_basis": "base",
        "minimum": "90000",
        "midpoint": "100000",
        "maximum": "110000",
        "reason": "Test band",
    }
    api(client, "POST", "/salary-bands", band, 201)
    return refs


def test_band_health_counts_gaps_and_costs(client, population):
    health = api(client, "POST", "/analytics/band-health", {})
    assert (health["headcount"], health["compared"], health["unassigned"]) == (5, 3, 2)
    assert (health["below"], health["within"], health["above"]) == (1, 1, 1)
    assert Decimal(health["cost_to_minimum"]) == 10000  # E3: 80k up to the 90k minimum.
    assert Decimal(health["excess_over_maximum"]) == 10000  # E2: 120k over the 110k maximum.
    assert Decimal(health["cost_to_minimum_share"]) == Decimal("0.0333")  # Of 300k compared pay.
    assert Decimal(health["average_compa_ratio"]) == 1
    [cell] = health["cells"]
    assert (cell["grade"], cell["country"], cell["headcount"]) == ("Grade 1", "IN", 3)
    counts = {bucket["min"]: bucket["count"] for bucket in health["compa_distribution"] if bucket["count"]}
    assert counts == {"0.80": 1, "1.00": 1, "1.20": 1}
    filtered = api(client, "POST", "/analytics/band-health", {"filters": {"department_ids": [population["OPS"]]}})
    assert (filtered["compared"], filtered["above"]) == (1, 1)


def test_pay_structure_compares_grades_within_a_country(client, population):
    structure = api(client, "POST", "/analytics/pay-structure", {})
    assert structure["country"] == "IN" and structure["countries"] == ["IN", "US"]  # Largest by default.
    grade1, grade2 = structure["grades"]
    assert (grade1["grade"], grade1["headcount"], Decimal(grade1["median"])) == ("Grade 1", 3, 100000)
    assert Decimal(grade1["p10"]) == 84000 and Decimal(grade1["p90"]) == 116000
    assert Decimal(grade1["band"]["midpoint"]) == 100000 and grade1["step_up"] is None
    assert grade2["band"] is None and Decimal(grade2["step_up"]) == 1  # 200k median vs 100k.
    assert grade1["overlaps_next"] is False
    assert Decimal(grade1["mix"]["base_amount"]) == Decimal("0.7692")  # 300k base of 390k CTC.

    ctc = api(client, "POST", "/analytics/pay-structure", {"measure": "ctc", "country": "US"})
    assert ctc["country"] == "US" and Decimal(ctc["grades"][0]["median"]) == 130000
    assert ctc["grades"][0]["band"] is None  # Bands compare base pay, not CTC.
    missing = api(client, "POST", "/analytics/pay-structure", {"country": "JP"}, 422)
    assert missing["error"]["code"] == "INVALID_COUNTRY"


def test_pay_structure_follows_grade_levels_and_shows_inversions(client, population):
    """Grade 1 made the senior grade: its lower median must show as a negative step, not be re-sorted away."""
    revision = api(client, "GET", "/reference-data")["data_revision"]
    body = {"expected_data_revision": revision, "level": 3}
    api(client, "PATCH", f"/reference-data/job_grades/{population['G1']}", body)
    grade2, grade1 = api(client, "POST", "/analytics/pay-structure", {})["grades"]
    assert (grade2["grade"], grade1["grade"]) == ("Grade 2", "Grade 1")
    assert Decimal(grade1["step_up"]) == Decimal("-0.5")  # 100k median after 200k.
    assert grade2["overlaps_next"] is True


def test_pay_structure_compares_shared_level_grades_to_the_next_distinct_level(client, population):
    revision = api(client, "GET", "/reference-data")["data_revision"]
    same_level = api(
        client,
        "PATCH",
        f"/reference-data/job_grades/{population['G2']}",
        {"expected_data_revision": revision, "level": 1},
    )
    senior = api(
        client,
        "POST",
        "/reference-data/job_grades",
        {"expected_data_revision": same_level["data_revision"], "code": "G3", "name": "Grade 3", "level": 2},
        201,
    )
    body = employee_body(population, senior["data_revision"], code="E6", base="180000")
    api(client, "POST", "/employees", {**body, "grade_id": senior["id"]}, 201)

    grade1, grade2, grade3 = api(client, "POST", "/analytics/pay-structure", {})["grades"]
    assert grade1["step_up"] is None and grade2["step_up"] is None
    assert Decimal(grade3["step_up"]) == Decimal("0.6364")  # 180k vs pooled median of 110k.
    assert not grade1["overlaps_next"] and grade2["overlaps_next"]


def test_pay_equity_compares_like_with_like(client, population):
    equity = api(client, "POST", "/analytics/pay-equity", {"dimension": "department"})
    assert equity["dimensions"][:3] == ["country", "department", "job_title"]
    groups = {group["label"]: group for group in equity["groups"]}
    assert Decimal(groups["Operations"]["index"]) == Decimal("0.2")  # 120k vs a 100k peer median.
    assert Decimal(groups["Engineering"]["index"]) == 0
    assert groups["Engineering"]["headcount"] == 4
    [widest, *_] = equity["widest_spreads"]
    assert (widest["grade"], widest["country"], Decimal(widest["spread"])) == ("Grade 1", "IN", Decimal("1.3810"))

    by_country = api(client, "POST", "/analytics/pay-equity", {"dimension": "country"})
    assert {g["key"]: Decimal(g["index"]) for g in by_country["groups"]} == {"IN": 0, "US": 0}
    invalid = api(client, "POST", "/analytics/pay-equity", {"dimension": "Shoe size"}, 422)
    assert invalid["error"]["code"] == "INVALID_DIMENSION"


def test_insights_cover_active_employees_only(client):
    body = {"filters": {"statuses": ["archived"]}}
    for path in ("/analytics/band-health", "/analytics/pay-structure", "/analytics/pay-equity"):
        assert api(client, "POST", path, body, 422)["error"]["code"] == "INVALID_REPORT_POPULATION"


def test_band_map_shows_fit_and_populations_without_a_band(client, population):
    cells = {(c["grade"], c["country"]): c for c in api(client, "GET", "/salary-bands")["cells"]}
    banded = cells[("Grade 1", "IN")]
    assert (banded["headcount"], banded["below"], banded["within"], banded["above"]) == (3, 1, 1, 1)
    assert Decimal(banded["median_pay"]) == 100000 and Decimal(banded["midpoint_gap"]) == 0
    assert banded["version"]["comparison_basis"] == "base" and banded["version"]["active"] is True
    for scope in (("Grade 1", "US"), ("Grade 2", "IN")):  # Employees with no band to compare against.
        assert cells[scope]["band_id"] is None and cells[scope]["version"] is None
        assert cells[scope]["headcount"] == 1


def test_band_pay_lists_member_pay_for_what_if_ranges(client, population):
    [cell] = [c for c in api(client, "GET", "/salary-bands")["cells"] if c["band_id"]]
    pay = api(client, "GET", f"/salary-bands/{cell['band_id']}/pay")
    assert [Decimal(value) for value in pay["pays"]] == [80000, 100000, 120000]
    assert pay["without_pay"] == 0 and pay["version"]["id"] == cell["version"]["id"]
    assert api(client, "GET", f"/salary-bands/{cell['band_id']}/pay?as_of=2023-12-31", expected=404)["error"][
        "code"
    ] == ("BAND_NOT_EFFECTIVE")
    api(client, "GET", "/salary-bands/missing/pay", expected=404)


def test_retired_band_keeps_its_employees(client, population):
    [cell] = [c for c in api(client, "GET", "/salary-bands")["cells"] if c["band_id"]]
    revision = api(client, "GET", "/reference-data")["data_revision"]
    version = {
        "expected_data_revision": revision,
        "effective_date": "2025-01-01",
        "comparison_basis": "base",
        "minimum": "90000",
        "midpoint": "100000",
        "maximum": "110000",
        "active": False,
        "reason": "Retired",
    }
    api(client, "POST", f"/salary-bands/{cell['band_id']}/versions", version, 201)
    retired = next(c for c in api(client, "GET", "/salary-bands")["cells"] if c["band_id"] == cell["band_id"])
    assert retired["version"]["active"] is False
    assert retired["headcount"] == 3 and retired["within"] == 0  # Uncompared while retired.
    assert len(api(client, "GET", f"/salary-bands/{cell['band_id']}/pay")["pays"]) == 3


def test_retired_role_band_preview_includes_employees_on_the_default_band(client, population):
    """Reactivating a role band moves its role's employees off the grade default, so its preview must count them."""
    revision = api(client, "GET", "/reference-data")["data_revision"]
    role = {
        "expected_data_revision": revision,
        "country": "IN",
        "grade_id": population["G1"],
        "job_title_id": population["DEV"],
        "effective_date": "2024-01-01",
        "comparison_basis": "base",
        "minimum": "95000",
        "midpoint": "105000",
        "maximum": "115000",
        "reason": "Developer band",
    }
    created = api(client, "POST", "/salary-bands", role, 201)
    retire = {
        **{key: role[key] for key in ("comparison_basis", "minimum", "midpoint", "maximum")},
        "expected_data_revision": created["data_revision"],
        "effective_date": "2025-01-01",
        "active": False,
        "reason": "Retired",
    }
    api(client, "POST", f"/salary-bands/{created['id']}/versions", retire, 201)
    default = next(c for c in api(client, "GET", "/salary-bands")["cells"] if c["band_id"] and not c["job_title_id"])
    assert default["headcount"] == 3  # The developers fell back to the grade default.
    pay = api(client, "GET", f"/salary-bands/{created['id']}/pay")
    assert [Decimal(value) for value in pay["pays"]] == [80000, 100000, 120000]
