import pytest
from support import HR_EMAIL, api, create_employee, make_settings

from app import cli
from app.core import DomainError


def test_demo_seed_loads_employees_and_bands_once(client, factory, monkeypatch, tmp_path):
    source = tmp_path / "demo.csv"
    source.write_text(
        "Employee ID,Full Name,Joining Date,Country,Department,Job Title,Grade,Base Salary,"
        "Fixed Allowance,Annual Variable,Employer Contributions,Annual Benefits,Annual Equity\n"
        "DEMO1,Asha Rao,2024-01-01,IN,Engineering,Developer,G1,100000,0,0,0,0,0\n"
        "DEMO2,Arjun Shah,2024-01-02,IN,Engineering,Developer,G1,150000,0,0,0,0,0\n"
        "DEMO3,Kiran Das,2024-01-03,IN,Engineering,Developer,G1,200000,0,0,0,0,0\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(cli, "DEMO_WORKBOOK", source)
    monkeypatch.setattr(cli, "DEMO_EMPLOYEES", 3)
    config = make_settings(hr_email=HR_EMAIL)

    with factory.begin() as db:
        assert cli.seed_demo(db, config) == "Seeded 3 synthetic employees and 1 salary band."
    health = api(client, "POST", "/analytics/band-health", {})
    assert (health["headcount"], health["below"], health["within"], health["above"]) == (3, 1, 1, 1)
    [band] = api(client, "GET", "/salary-bands")["cells"]
    assert band["version"]["effective_date"] == "2024-01-03"

    with factory.begin() as db:
        assert cli.seed_demo(db, config) == "Demo data is already seeded."
    assert api(client, "GET", "/employees")["total"] == 3
    assert api(client, "GET", "/imports")["total"] == 1
    assert api(client, "GET", "/reference-data")["data_revision"] == health["data_revision"]


def test_demo_seed_refuses_existing_organization_data(client, factory, configured):
    refs, revision = configured
    employee = create_employee(client, refs, revision)
    config = make_settings(hr_email=HR_EMAIL)

    with pytest.raises(DomainError, match="Seed a fresh demo database"), factory.begin() as db:
        cli.seed_demo(db, config)

    assert api(client, "GET", "/employees")["total"] == 1
    assert api(client, "GET", "/reference-data")["data_revision"] == employee["data_revision"]
