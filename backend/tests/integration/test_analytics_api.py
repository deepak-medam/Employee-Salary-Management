from decimal import Decimal
from io import BytesIO

from openpyxl import load_workbook
from support import BASE, api, create_employee, pay_body, status_body

from app.reports import SnapshotReport, TrendReport


def test_empty_organization_report(client):
    report = api(client, "POST", "/analytics/query", {"metrics": ["headcount", "total", "band_counts"]})
    [group] = report["groups"]
    assert group["key"] == "organization" and group["headcount"] == 0 and group["total"] is None
    assert group["band_counts"]["unassigned"] == 0


def test_snapshot_metrics_and_contract(client, configured):
    refs, rev = configured
    first = create_employee(client, refs, rev, base="100000")
    second = create_employee(client, refs, first["data_revision"], code="0002", base="300000")
    report = api(
        client,
        "POST",
        "/analytics/query",
        {
            "measure": "base",
            "metrics": ["headcount", "total", "mean", "median", "min", "max", "p90", "distribution"],
            "expected_data_revision": second["data_revision"],
        },
    )
    [group] = SnapshotReport.model_validate(report).groups
    assert (group.headcount, group.covered_headcount, group.missing_measure) == (2, 2, 0)
    assert Decimal(group.total) == 400000 and Decimal(group.mean) == 200000
    assert Decimal(group.median) == 200000 and Decimal(group.p90) == 280000
    assert (Decimal(group.min), Decimal(group.max)) == (100000, 300000)
    assert sum(bucket.count for bucket in group.distribution) == 2
    stale = {"expected_data_revision": rev}
    assert api(client, "POST", "/analytics/query", stale, 409)["error"]["code"] == "STALE_REVISION"


def test_trend_report_returns_one_point_per_period(client, configured):
    refs, rev = configured
    create_employee(client, refs, rev, joining="2024-02-15")
    report = api(
        client, "POST", "/analytics/query", {"time": {"mode": "trend", "from": "2024-01-01", "to": "2024-03-31"}}
    )
    points = TrendReport.model_validate(report).points
    assert [str(p.as_of) for p in points] == ["2024-01-31", "2024-02-29", "2024-03-31"]
    assert [p.groups[0].headcount for p in points] == [0, 1, 1]
    drill = api(
        client, "POST", "/analytics/employees", {"time": {"mode": "trend", "from": "2024-01-01", "to": "2024-03-31"}}
    )
    assert drill["as_of"] == "2024-03-31" and drill["total"] == 1  # Employees as of the last point.


def test_analytics_only_cover_active_employees(client):
    body = {"filters": {"statuses": ["active", "archived"]}}
    for path in ("/analytics/query", "/analytics/employees", "/analytics/export"):
        assert api(client, "POST", path, body, 422)["error"]["code"] == "INVALID_REPORT_POPULATION"


def test_workforce_change_reconciles_employees_and_ctc(client, configured):
    refs, rev = configured
    continuing = create_employee(client, refs, rev)
    leaving = create_employee(client, refs, continuing["data_revision"], code="0002", base="200000")
    revised = api(
        client, "POST", f"/employees/{continuing['id']}/compensation", pay_body(leaving["data_revision"]), 201
    )
    archived = api(
        client,
        "POST",
        f"/employees/{leaving['id']}/statuses",
        status_body(revised["data_revision"], "archived", "2025-02-01", "Left"),
        201,
    )
    entered = create_employee(client, refs, archived["data_revision"], code="0003", base="120000", joining="2025-03-01")
    uncovered = create_employee(client, refs, entered["data_revision"], code="0004", pay=False)
    api(client, "POST", f"/employees/{uncovered['id']}/compensation", pay_body(uncovered["data_revision"]), 201)
    change = api(client, "POST", "/analytics/workforce-change", {"from": "2024-12-31", "as_of": "2025-12-31"})
    assert change["before"]["headcount"] == change["after"]["headcount"] == 3
    assert (change["before"]["covered_headcount"], change["after"]["covered_headcount"]) == (2, 3)
    assert {key: Decimal(row["change_inr"]) for key, row in change["drivers"].items()} == {
        "entered": 150000,
        "left": -230000,
        "continuing_pay": 50000,
        "coverage": 180000,
    }
    assert Decimal(change["net_change_inr"]) == 150000
    report = api(
        client,
        "POST",
        "/analytics/query",
        {"time": {"mode": "snapshot", "as_of": "2025-12-31"}, "metrics": ["component_mix"]},
    )
    assert Decimal(report["groups"][0]["component_mix"]["base_amount"]["total"]) == 420000
    backwards = {"from": "2025-12-31", "as_of": "2024-12-31"}
    assert api(client, "POST", "/analytics/workforce-change", backwards, 422)["error"]["code"] == "INVALID_PERIOD"


def test_export_matches_report_and_neutralizes_cells(client, configured):
    refs, rev = configured
    e = create_employee(client, refs, rev)
    requested = {"expected_data_revision": e["data_revision"]}
    report = api(client, "POST", "/analytics/query", requested)
    excel = client.post(BASE + "/analytics/export", json=requested)
    assert excel.status_code == 200
    assert excel.headers["content-disposition"] == 'attachment; filename="compensation-report-inr.xlsx"'
    values = list(load_workbook(BytesIO(excel.content)).active.values)
    assert len(values) == 2
    assert Decimal(values[1][values[0].index("amount_inr")]) == Decimal(report["groups"][0]["total"])
    summary = client.post(BASE + "/analytics/export", json={**requested, "kind": "summary", "format": "csv"})
    assert summary.status_code == 200 and "130000" in summary.text
    assert summary.text.lstrip("\ufeff").startswith("as_of,measure,group,headcount")
