"""Unit and integration tests for free salary benchmarks & disclosures."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from fastapi import HTTPException
import openpyxl
import pytest

from sidequest.agents import salaries as salaries_agent
from sidequest.agents.salaries import (
    aggregate_salaries,
    compute_percentiles,
    discover_ashby_boards,
    ensure_schema,
    fetch_bls_oews,
    ingest_ashby_board,
    ingest_h1b,
    normalize_to_yearly,
    run,
    summarize_by_group,
)
from sidequest.config import Settings
from sidequest.db import DB
from sidequest.routes import salaries as salaries_routes


class FakeResponse:
    def __init__(
        self,
        *,
        json_data: Any = None,
        text: str | None = None,
        content: bytes | None = None,
        status_code: int = 200,
    ) -> None:
        self._json = json_data
        self.text = text or ""
        if content is not None:
            self.content = content
        elif text is not None:
            self.content = text.encode("utf-8")
        else:
            self.content = b""
        self.status_code = status_code

    def json(self) -> Any:
        return self._json


def test_normalize_to_yearly() -> None:
    assert normalize_to_yearly(100, "hour") == 208000
    assert normalize_to_yearly(100, "1 HOUR") == 208000
    assert normalize_to_yearly(15000, "month") == 180000
    assert normalize_to_yearly(6000, "bi-weekly") == 156000
    assert normalize_to_yearly(3000, "week") == 156000
    assert normalize_to_yearly(190000, "year") == 190000
    assert normalize_to_yearly("$175,000") == 175000

    with pytest.raises(ValueError):
        normalize_to_yearly(100000, "decade")

    with pytest.raises(ValueError):
        normalize_to_yearly(0, "year")

    with pytest.raises(ValueError):
        normalize_to_yearly(-50, "hour")

    with pytest.raises(ValueError):
        normalize_to_yearly("not-a-number", "year")


def test_ashby_ingestion(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = DB(tmp_path / "t.db")
    ensure_schema(db)

    db.run(
        "INSERT INTO postings(id, board, company, title, url, location, text, fetched_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        "ab-sierra-1",
        "ashby",
        "Sierra",
        "Forward Deployed Engineer",
        "https://jobs.ashbyhq.com/sierra/job-1",
        "San Francisco, CA",
        "Build agents",
        "2026-11-24T00:00:00+00:00",
    )
    settings = Settings({"ashby_boards": ["openai", "sierra"]})
    assert discover_ashby_boards(db, settings) == ["openai", "sierra"]

    mock_payload = {
        "organizationName": "Sierra",
        "jobs": [
            {
                "id": "j-annual",
                "title": "Forward Deployed AI Engineer",
                "jobUrl": "https://jobs.ashbyhq.com/sierra/j-annual",
                "location": "San Francisco, CA",
                "address": {
                    "postalAddress": {
                        "addressLocality": "San Francisco",
                        "addressRegion": "CA",
                    }
                },
                "compensation": {
                    "summaryComponents": [
                        {
                            "compensationType": "Salary",
                            "interval": "1 YEAR",
                            "currencyCode": "USD",
                            "minValue": 180000,
                            "maxValue": 240000,
                        }
                    ]
                },
            },
            {
                "id": "j-hourly",
                "title": "AI Solutions Engineer",
                "jobUrl": "https://jobs.ashbyhq.com/sierra/j-hourly",
                "location": "New York, NY",
                "address": {
                    "postalAddress": {
                        "addressLocality": "New York",
                        "addressRegion": "NY",
                    }
                },
                "compensation": {
                    "summaryComponents": [
                        {
                            "compensationType": "BaseSalary",
                            "interval": "hour",
                            "currencyCode": "USD",
                            "minValue": 90,
                            "maxValue": 110,
                        }
                    ]
                },
            },
            {
                "id": "j-tiers",
                "title": "Applied AI Engineer",
                "jobUrl": "https://jobs.ashbyhq.com/sierra/j-tiers",
                "location": "Seattle, WA",
                "address": {
                    "postalAddress": {
                        "addressLocality": "Seattle",
                        "addressRegion": "WA",
                    }
                },
                "compensation": {
                    "compensationTiers": [
                        {
                            "components": [
                                {
                                    "compensationType": "Salary",
                                    "format": "year",
                                    "currencyCode": "USD",
                                    "minValue": 200000,
                                    "maxValue": 250000,
                                }
                            ]
                        }
                    ]
                },
            },
            {
                "id": "j-fallback",
                "title": "Software Engineer, Agents",
                "jobUrl": "https://jobs.ashbyhq.com/sierra/j-fallback",
                "location": "Remote",
                "compensation": {
                    "scrapeableCompensationSalarySummary": "$160K - $200K",
                },
            },
            {
                "id": "j-uncompensated",
                "title": "General Interest",
                "jobUrl": "https://jobs.ashbyhq.com/sierra/j-uncompensated",
                "location": "San Francisco, CA",
                "compensation": {},
            },
        ],
    }

    def fake_safe_get(url: str, *args: Any, **kwargs: Any) -> tuple[FakeResponse, str]:
        assert "includeCompensation=true" in url
        return FakeResponse(json_data=mock_payload), url

    monkeypatch.setattr(salaries_agent, "safe_get", fake_safe_get)
    count = ingest_ashby_board(db, "sierra")
    assert count == 4

    rows = {r["id"]: r for r in db.all("SELECT * FROM salaries WHERE source = 'ashby'")}
    assert len(rows) == 4
    assert "ashby:sierra:j-uncompensated" not in rows

    r_annual = rows["ashby:sierra:j-annual"]
    assert r_annual["min_yearly"] == 180000
    assert r_annual["max_yearly"] == 240000
    assert r_annual["mid_yearly"] == 210000
    assert r_annual["city"] == "San Francisco"
    assert r_annual["state"] == "CA"

    r_hourly = rows["ashby:sierra:j-hourly"]
    assert r_hourly["min_yearly"] == 90 * 2080
    assert r_hourly["max_yearly"] == 110 * 2080
    assert r_hourly["mid_yearly"] == 100 * 2080
    assert r_hourly["city"] == "New York"
    assert r_hourly["state"] == "NY"

    r_tiers = rows["ashby:sierra:j-tiers"]
    assert r_tiers["min_yearly"] == 200000
    assert r_tiers["max_yearly"] == 250000
    assert r_tiers["mid_yearly"] == 225000

    r_fallback = rows["ashby:sierra:j-fallback"]
    assert r_fallback["min_yearly"] == 160000
    assert r_fallback["max_yearly"] == 200000
    assert r_fallback["mid_yearly"] == 180000


def test_h1b_opt_in_and_csv_stream_filter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = DB(tmp_path / "t.db")
    ensure_schema(db)
    db.set_json("goal", {"target_role": "Forward Deployed Engineer / AI Engineer"})

    csv_text = "\n".join(
        [
            "CASE_NUMBER,CASE_STATUS,EMPLOYER_NAME,JOB_TITLE,WAGE_RATE_OF_PAY_FROM,WAGE_RATE_OF_PAY_TO,WAGE_UNIT_OF_PAY,WORKSITE_CITY,WORKSITE_STATE",
            "I-200-0001,CERTIFIED,Palantir Technologies,Forward Deployed Engineer,170000,210000,Year,New York,NY",
            "I-200-0002,CERTIFIED,OpenAI,AI Engineer,100,120,Hour,San Francisco,CA",
            "I-200-0003,DENIED,OpenAI,AI Engineer,220000,260000,Year,San Francisco,CA",
            "I-200-0004,CERTIFIED,Acme Corp,Corporate Accountant,95000,105000,Year,Austin,TX",
        ]
    )

    calls: list[str] = []
    h1b_url = "https://www.dol.gov/sites/dolgov/files/ETA/oflc/pdfs/LCA_Disclosure_Data_FY2026_Q1.csv"

    def fake_safe_get(url: str, *args: Any, **kwargs: Any) -> tuple[FakeResponse, str]:
        calls.append(url)
        return FakeResponse(text=csv_text), url

    monkeypatch.setattr(salaries_agent, "safe_get", fake_safe_get)

    # When h1b_enabled is False, run() skips H-1B download completely
    run(
        db,
        Settings(
            {
                "ashby_boards": [],
                "h1b_enabled": False,
                "h1b_url": h1b_url,
                "bls_enabled": False,
            }
        ),
    )
    assert calls == []
    assert db.all("SELECT * FROM salaries WHERE source = 'h1b'") == []

    # When invoked (or enabled), downloads once and stream-filters certified matching rows
    stored = ingest_h1b(db, h1b_url)
    assert stored == 2
    assert len(calls) == 1

    rows = {r["id"]: r for r in db.all("SELECT * FROM salaries WHERE source = 'h1b'")}
    assert set(rows.keys()) == {"h1b:I-200-0001", "h1b:I-200-0002"}

    r1 = rows["h1b:I-200-0001"]
    assert r1["company"] == "Palantir Technologies"
    assert r1["min_yearly"] == 170000
    assert r1["max_yearly"] == 210000
    assert r1["mid_yearly"] == 190000
    assert r1["location"] == "New York, NY"

    r2 = rows["h1b:I-200-0002"]
    assert r2["company"] == "OpenAI"
    assert r2["min_yearly"] == 100 * 2080
    assert r2["max_yearly"] == 120 * 2080
    assert r2["mid_yearly"] == 110 * 2080
    assert r2["location"] == "San Francisco, CA"

    # Second call does not re-fetch
    stored_again = ingest_h1b(db, h1b_url)
    assert stored_again == 0
    assert len(calls) == 1


def test_h1b_xlsx_streaming(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = DB(tmp_path / "t.db")
    ensure_schema(db)
    db.set_json("goal", {"target_role": "Forward Deployed Engineer / AI Engineer"})

    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(
        [
            "CASE_NUMBER",
            "CASE_STATUS",
            "EMPLOYER_NAME",
            "JOB_TITLE",
            "WAGE_RATE_OF_PAY_FROM",
            "WAGE_RATE_OF_PAY_TO",
            "WAGE_UNIT_OF_PAY",
            "WORKSITE_CITY",
            "WORKSITE_STATE",
        ]
    )
    ws.append(
        [
            "I-200-1001",
            "CERTIFIED",
            "Anthropic",
            "Forward Deployed Engineer",
            220000,
            260000,
            "Year",
            "San Francisco",
            "CA",
        ]
    )
    ws.append(
        [
            "I-200-1002",
            "CERTIFIED",
            "Scale AI",
            "AI Engineer",
            100,
            None,
            "Hour",
            "Seattle",
            "WA",
        ]
    )
    ws.append(
        [
            "I-200-1003",
            "WITHDRAWN",
            "Anthropic",
            "AI Engineer",
            200000,
            200000,
            "Year",
            "San Francisco",
            "CA",
        ]
    )
    ws.append(
        [
            "I-200-1004",
            "CERTIFIED",
            "Big Retail",
            "Store Manager",
            85000,
            95000,
            "Year",
            "Dallas",
            "TX",
        ]
    )

    buf = io.BytesIO()
    wb.save(buf)
    xlsx_bytes = buf.getvalue()

    xlsx_url = "https://www.dol.gov/sites/dolgov/files/ETA/oflc/pdfs/LCA_FY2026.xlsx"

    def fake_safe_get(url: str, *args: Any, **kwargs: Any) -> tuple[FakeResponse, str]:
        return FakeResponse(content=xlsx_bytes), url

    monkeypatch.setattr(salaries_agent, "safe_get", fake_safe_get)
    stored = ingest_h1b(db, xlsx_url)
    assert stored == 2

    rows = {r["id"]: r for r in db.all("SELECT * FROM salaries WHERE source = 'h1b'")}
    assert set(rows.keys()) == {"h1b:I-200-1001", "h1b:I-200-1002"}
    assert rows["h1b:I-200-1001"]["mid_yearly"] == 240000
    assert rows["h1b:I-200-1002"]["min_yearly"] == 208000
    assert rows["h1b:I-200-1002"]["max_yearly"] == 208000
    assert rows["h1b:I-200-1002"]["mid_yearly"] == 208000


def test_bls_oews_percentiles_and_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = DB(tmp_path / "t.db")
    ensure_schema(db)

    bls_payload = {
        "status": "REQUEST_SUCCEEDED",
        "Results": {
            "series": [
                {
                    "seriesID": "OEUN000000000000015125201",
                    "data": [{"year": "2025", "period": "A01", "value": "1,650,200"}],
                },
                {
                    "seriesID": "OEUN000000000000015125204",
                    "data": [{"year": "2025", "period": "A01", "value": "138,110"}],
                },
                {
                    "seriesID": "OEUN000000000000015125211",
                    "data": [{"year": "2025", "period": "A01", "value": "79,850"}],
                },
                {
                    "seriesID": "OEUN000000000000015125212",
                    "data": [{"year": "2025", "period": "A01", "value": "103,620"}],
                },
                {
                    "seriesID": "OEUN000000000000015125213",
                    "data": [
                        {"year": "2025", "period": "A01", "value": "-"},
                        {"year": "2024", "period": "A01", "value": "132,270"},
                    ],
                },
                {
                    "seriesID": "OEUN000000000000015125214",
                    "data": [{"year": "2025", "period": "A01", "value": "168,570"}],
                },
                {
                    "seriesID": "OEUN000000000000015125215",
                    "data": [{"year": "2025", "period": "A01", "value": "208,620"}],
                },
            ]
        },
    }

    calls: list[str] = []

    def fake_safe_get(url: str, *args: Any, **kwargs: Any) -> tuple[FakeResponse, str]:
        calls.append(url)
        return FakeResponse(json_data=bls_payload), url

    monkeypatch.setattr(salaries_agent, "safe_get", fake_safe_get)

    row = fetch_bls_oews(db, "15-1252")
    assert len(calls) == 1
    assert row["soc_code"] == "15-1252"
    assert row["soc_title"] == "Software Developers"
    assert row["year"] == 2025
    assert row["employment"] == 1650200
    assert row["mean"] == 138110
    assert row["p10"] == 79850
    assert row["p25"] == 103620
    assert row["p50"] == 132270
    assert row["p75"] == 168570
    assert row["p90"] == 208620

    # Cached call does not invoke safe_get again
    cached_row = fetch_bls_oews(db, "15-1252")
    assert cached_row == row
    assert len(calls) == 1


def test_aggregations_and_routes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    empty_db = DB(tmp_path / "empty.db")
    empty_pct = compute_percentiles([])
    assert empty_pct == {
        "n": 0,
        "min": None,
        "p10": None,
        "p25": None,
        "p50": None,
        "p75": None,
        "p90": None,
        "max": None,
        "mean": None,
    }
    empty_agg = aggregate_salaries(empty_db)
    assert empty_agg["n"] == 0
    assert empty_agg["p50"] is None
    assert empty_agg["by_source"] == {}
    assert empty_agg["by_company"] == []
    assert empty_agg["bls_benchmark"] is None

    db = DB(tmp_path / "t.db")
    ensure_schema(db)
    settings = Settings(
        {
            "ashby_boards": ["openai"],
            "h1b_enabled": True,
            "h1b_url": "https://www.dol.gov/lca.csv",
            "bls_enabled": True,
        }
    )
    db.set_json("goal", {"target_role": "Forward Deployed Engineer / AI Engineer"})

    ashby_payload = {
        "organizationName": "OpenAI",
        "jobs": [
            {
                "id": "o1",
                "title": "Forward Deployed Engineer",
                "jobUrl": "https://jobs.ashbyhq.com/openai/o1",
                "location": "San Francisco, CA",
                "address": {"postalAddress": {"addressLocality": "San Francisco", "addressRegion": "CA"}},
                "compensation": {
                    "summaryComponents": [
                        {
                            "compensationType": "Salary",
                            "interval": "year",
                            "currencyCode": "USD",
                            "minValue": 200000,
                            "maxValue": 240000,
                        }
                    ]
                },
            },
            {
                "id": "o2",
                "title": "AI Engineer",
                "jobUrl": "https://jobs.ashbyhq.com/openai/o2",
                "location": "San Francisco, CA",
                "address": {"postalAddress": {"addressLocality": "San Francisco", "addressRegion": "CA"}},
                "compensation": {
                    "summaryComponents": [
                        {
                            "compensationType": "Salary",
                            "interval": "year",
                            "currencyCode": "USD",
                            "minValue": 240000,
                            "maxValue": 280000,
                        }
                    ]
                },
            },
        ],
    }

    csv_text = "\n".join(
        [
            "CASE_NUMBER,CASE_STATUS,EMPLOYER_NAME,JOB_TITLE,WAGE_RATE_OF_PAY_FROM,WAGE_RATE_OF_PAY_TO,WAGE_UNIT_OF_PAY,WORKSITE_CITY,WORKSITE_STATE",
            "H-1,CERTIFIED,Palantir,Forward Deployed Engineer,180000,200000,Year,New York,NY",
        ]
    )

    bls_payload = {
        "Results": {
            "series": [
                {"seriesID": "OEUN000000000000015125201", "data": [{"year": "2025", "value": "1650000"}]},
                {"seriesID": "OEUN000000000000015125204", "data": [{"year": "2025", "value": "140000"}]},
                {"seriesID": "OEUN000000000000015125211", "data": [{"year": "2025", "value": "80000"}]},
                {"seriesID": "OEUN000000000000015125212", "data": [{"year": "2025", "value": "105000"}]},
                {"seriesID": "OEUN000000000000015125213", "data": [{"year": "2025", "value": "132270"}]},
                {"seriesID": "OEUN000000000000015125214", "data": [{"year": "2025", "value": "170000"}]},
                {"seriesID": "OEUN000000000000015125215", "data": [{"year": "2025", "value": "210000"}]},
            ]
        }
    }

    def fake_safe_get(url: str, *args: Any, **kwargs: Any) -> tuple[FakeResponse, str]:
        if "ashbyhq.com" in url:
            return FakeResponse(json_data=ashby_payload), url
        if "dol.gov" in url:
            return FakeResponse(text=csv_text), url
        return FakeResponse(json_data=bls_payload), url

    monkeypatch.setattr(salaries_agent, "safe_get", fake_safe_get)
    monkeypatch.setattr(salaries_routes, "open_db", lambda: (db, settings))

    refreshed = salaries_routes.post_refresh()
    assert refreshed["n"] == 3
    assert "salaries: n=3 (ashby=2, h1b=1)" in refreshed["summary"]
    assert refreshed["p50"] == 220000
    assert refreshed["by_source"]["ashby"]["n"] == 2
    assert refreshed["by_source"]["h1b"]["n"] == 1
    assert refreshed["bls_benchmark"]["p50"] == 132270

    summary = salaries_routes.get_summary(state="CA")
    assert summary["n"] == 2
    assert summary["min"] == 220000
    assert summary["max"] == 260000

    groups = salaries_routes.get_groups(by="company", min_n=1)
    assert groups["n"] == 3
    assert groups["group_by"] == "company"
    assert [g["key"] for g in groups["groups"]] == ["OpenAI", "Palantir"]
    assert all("n" in g for g in groups["groups"])

    with pytest.raises(HTTPException) as exc_info:
        salaries_routes.get_groups(by="invalid_col")
    assert exc_info.value.status_code == 400

    records = salaries_routes.get_records(source="h1b", limit=10)
    assert records["n"] == 1
    assert records["items"][0]["company"] == "Palantir"

    bls_res = salaries_routes.get_bls(soc="15-1252")
    assert bls_res["soc_code"] == "15-1252"
    assert bls_res["benchmark"]["p50"] == 132270
