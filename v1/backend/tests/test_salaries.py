"""Unit and integration tests for free salary benchmarks & disclosures."""

from __future__ import annotations

from collections.abc import Iterator
import contextlib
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
    download_h1b_file,
    ensure_schema,
    fetch_bls_oews,
    ingest_ashby_board,
    ingest_h1b,
    iter_h1b_file,
    normalize_to_yearly,
    open_h1b_stream,
    run,
    summarize_by_group,
    validate_dol_url,
)
from sidequest.config import Settings
from sidequest.db import DB
from sidequest.net import UnsafeURL
from sidequest.routes import salaries as salaries_routes


class FakeResponse:
    """Mock HTTP response for safe_get non-streaming endpoints (Ashby & BLS)."""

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


class FakeStreamingResponse:
    """Mock streaming HTTP response for H-1B downloads.

    Asserts that content is strictly streamed and never read wholly into memory.
    """

    def __init__(
        self,
        chunks: list[bytes],
        headers: dict[str, str] | None = None,
        status_code: int = 200,
    ) -> None:
        self._chunks = list(chunks)
        self.headers = headers or {}
        self.status_code = status_code
        self.is_redirect = False

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise HTTPException(self.status_code)

    def iter_bytes(self, chunk_size: int = 65536) -> Iterator[bytes]:
        for c in self._chunks:
            yield c

    def read(self) -> bytes:
        raise AssertionError("must stream: read() is forbidden on LCA response")

    @property
    def content(self) -> bytes:
        raise AssertionError("must stream: content is forbidden on LCA response")

    @property
    def text(self) -> str:
        raise AssertionError("must stream: text is forbidden on LCA response")

    def close(self) -> None:
        pass


@pytest.fixture(autouse=True)
def default_mock_vetted_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure all tests are completely offline and deterministic by default."""
    monkeypatch.setattr(salaries_agent, "vetted_ip", lambda url: "23.10.228.117")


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


def test_h1b_url_and_ssrf_enforcement(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify dol.gov URL validation and vetted_ip SSRF enforcement before making requests."""
    db = DB(tmp_path / "t.db")
    ensure_schema(db)

    stream_opened = False

    @contextlib.contextmanager
    def fake_stream(*args: Any, **kwargs: Any) -> Iterator[Any]:
        nonlocal stream_opened
        stream_opened = True
        yield FakeStreamingResponse([b"fake"])

    monkeypatch.setattr(salaries_agent, "open_h1b_stream", fake_stream)

    # 1. Non-HTTPS must be rejected
    with pytest.raises(UnsafeURL, match="HTTPS"):
        ingest_h1b(db, "http://www.dol.gov/lca.csv")
    assert not stream_opened

    # 2. Host outside dol.gov must be rejected
    with pytest.raises(UnsafeURL, match="dol.gov"):
        ingest_h1b(db, "https://evil.com/lca.csv")
    assert not stream_opened

    # 3. Lookalike host (evildol.gov) must be rejected
    with pytest.raises(UnsafeURL, match="dol.gov"):
        ingest_h1b(db, "https://evildol.gov/lca.csv")
    assert not stream_opened

    # 4. Host ending with something else (dol.gov.evil.com) must be rejected
    with pytest.raises(UnsafeURL, match="dol.gov"):
        ingest_h1b(db, "https://dol.gov.evil.com/lca.csv")
    assert not stream_opened

    # 5. When vetted_ip raises UnsafeURL, ingest_h1b must raise UnsafeURL without opening a stream
    def fake_unvetted(url: str) -> str:
        raise UnsafeURL(f"Private address blocked for {url}")

    monkeypatch.setattr(salaries_agent, "vetted_ip", fake_unvetted)

    with pytest.raises(UnsafeURL, match="Private address blocked"):
        ingest_h1b(db, "https://www.dol.gov/lca.csv")
    assert not stream_opened


def test_streaming_csv_download_and_disk_iteration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify chunked streaming to ~/.sidequest/cache/h1b and disk-backed row iteration."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    db = DB(tmp_path / "t.db")
    ensure_schema(db)
    db.set_json("goal", {"target_role": "Forward Deployed Engineer / AI Engineer"})

    chunk1 = (
        b"CASE_NUMBER,CASE_STATUS,EMPLOYER_NAME,JOB_TITLE,"
        b"WAGE_RATE_OF_PAY_FROM,WAGE_RATE_OF_PAY_TO,WAGE_UNIT_OF_PAY,WORKSITE_CITY,WORKSITE_STATE\n"
    )
    chunk2 = b"I-200-S1,CERTIFIED,Anthropic,Forward Deployed Engineer,200000,240000,Year,San Francisco,CA\n"
    chunk3 = b"I-200-S2,CERTIFIED,Scale AI,AI Engineer,95,115,Hour,New York,NY\n"
    chunk4 = b"I-200-S3,DENIED,Anthropic,AI Engineer,200000,240000,Year,San Francisco,CA\n"

    all_bytes = chunk1 + chunk2 + chunk3 + chunk4
    fake_resp = FakeStreamingResponse(
        [chunk1, chunk2, chunk3, chunk4],
        headers={"Content-Length": str(len(all_bytes))},
    )

    monkeypatch.setattr(
        salaries_agent,
        "open_h1b_stream",
        lambda *args, **kwargs: contextlib.nullcontext(fake_resp),
    )

    h1b_url = "https://www.dol.gov/sites/dolgov/files/ETA/oflc/pdfs/LCA_Disclosure_Data_FY2026_Q1.csv"
    stored = ingest_h1b(db, h1b_url)
    assert stored == 2

    # Assert cache file exists on disk with exact expected byte size
    expected_cache_file = tmp_path / ".sidequest" / "cache" / "h1b" / "LCA_Disclosure_Data_FY2026_Q1.csv"
    assert expected_cache_file.exists()
    assert expected_cache_file.stat().st_size == len(all_bytes)

    # Verify rows in SQLite
    rows = {r["id"]: r for r in db.all("SELECT * FROM salaries WHERE source = 'h1b'")}
    assert set(rows.keys()) == {"h1b:I-200-S1", "h1b:I-200-S2"}
    assert rows["h1b:I-200-S1"]["company"] == "Anthropic"
    assert rows["h1b:I-200-S1"]["mid_yearly"] == 220000
    assert rows["h1b:I-200-S2"]["mid_yearly"] == 105 * 2080


def test_same_size_cache_resume(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify that matching Content-Length reuses cached file on disk without re-downloading."""
    cache_dir = tmp_path / ".sidequest" / "cache" / "h1b"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached_file = cache_dir / "lca_resume.csv"

    initial_csv = (
        b"CASE_NUMBER,CASE_STATUS,EMPLOYER_NAME,JOB_TITLE,"
        b"WAGE_RATE_OF_PAY_FROM,WAGE_RATE_OF_PAY_TO,WAGE_UNIT_OF_PAY,WORKSITE_CITY,WORKSITE_STATE\n"
        b"I-200-R1,CERTIFIED,Palantir,Forward Deployed Engineer,190000,210000,Year,New York,NY\n"
    )
    cached_file.write_bytes(initial_csv)
    initial_size = len(initial_csv)

    db = DB(tmp_path / "t.db")
    ensure_schema(db)
    db.set_json("goal", {"target_role": "Forward Deployed Engineer"})

    class FakeNoDownloadResponse(FakeStreamingResponse):
        def iter_bytes(self, chunk_size: int = 65536) -> Iterator[bytes]:
            raise AssertionError("should not re-download: iter_bytes() was called!")

    resume_resp = FakeNoDownloadResponse([], headers={"Content-Length": str(initial_size)})
    monkeypatch.setattr(
        salaries_agent,
        "open_h1b_stream",
        lambda *args, **kwargs: contextlib.nullcontext(resume_resp),
    )

    url = "https://www.dol.gov/lca_resume.csv"
    stored = ingest_h1b(db, url, cache_dir=cache_dir, force=True)
    assert stored == 1

    row = db.one("SELECT * FROM salaries WHERE id = 'h1b:I-200-R1'")
    assert row is not None
    assert row["company"] == "Palantir"
    assert row["mid_yearly"] == 200000

    # When Content-Length differs, the stream is consumed and the file is updated
    new_csv = (
        b"CASE_NUMBER,CASE_STATUS,EMPLOYER_NAME,JOB_TITLE,"
        b"WAGE_RATE_OF_PAY_FROM,WAGE_RATE_OF_PAY_TO,WAGE_UNIT_OF_PAY,WORKSITE_CITY,WORKSITE_STATE\n"
        b"I-200-R2,CERTIFIED,Palantir Technologies Inc,Senior Forward Deployed Engineer,220000,260000,Year,New York,NY\n"
    )
    new_size = len(new_csv)
    assert new_size != initial_size

    update_resp = FakeStreamingResponse([new_csv], headers={"Content-Length": str(new_size)})
    monkeypatch.setattr(
        salaries_agent,
        "open_h1b_stream",
        lambda *args, **kwargs: contextlib.nullcontext(update_resp),
    )

    stored_new = ingest_h1b(db, url, cache_dir=cache_dir, force=True)
    assert stored_new == 1
    assert cached_file.stat().st_size == new_size
    assert cached_file.read_bytes() == new_csv

    updated_row = db.one("SELECT * FROM salaries WHERE id = 'h1b:I-200-R2'")
    assert updated_row is not None
    assert updated_row["mid_yearly"] == 240000


def test_streaming_xlsx_with_openpyxl_read_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify streaming .xlsx download and disk-backed openpyxl read_only parsing."""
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
            "I-200-X1",
            "CERTIFIED",
            "Google",
            "Forward Deployed Engineer",
            210000,
            250000,
            "Year",
            "Mountain View",
            "CA",
        ]
    )
    ws.append([None, None, None, None, None, None, None, None, None])  # empty row
    ws.append(
        [
            "I-200-X2",
            "CERTIFIED",
            "Meta",
            "AI Engineer",
            120,
            140,
            "Hour",
            "Menlo Park",
            "CA",
        ]
    )
    ws.append(
        [
            "I-200-X3",
            "DENIED",
            "Google",
            "AI Engineer",
            200000,
            220000,
            "Year",
            "Mountain View",
            "CA",
        ]
    )

    buf = io.BytesIO()
    wb.save(buf)
    xlsx_bytes = buf.getvalue()

    chunks = [xlsx_bytes[: len(xlsx_bytes) // 2], xlsx_bytes[len(xlsx_bytes) // 2 :]]
    fake_resp = FakeStreamingResponse(
        chunks,
        headers={"Content-Length": str(len(xlsx_bytes))},
    )

    monkeypatch.setattr(
        salaries_agent,
        "open_h1b_stream",
        lambda *args, **kwargs: contextlib.nullcontext(fake_resp),
    )

    cache_dir = tmp_path / "cache"
    url = "https://www.dol.gov/sites/dolgov/files/ETA/oflc/pdfs/LCA_FY2026.xlsx"
    stored = ingest_h1b(db, url, cache_dir=cache_dir)
    assert stored == 2

    assert (cache_dir / "LCA_FY2026.xlsx").exists()
    rows = {r["id"]: r for r in db.all("SELECT * FROM salaries WHERE source = 'h1b'")}
    assert set(rows.keys()) == {"h1b:I-200-X1", "h1b:I-200-X2"}
    assert rows["h1b:I-200-X1"]["mid_yearly"] == 230000
    assert rows["h1b:I-200-X2"]["mid_yearly"] == 130 * 2080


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

    @contextlib.contextmanager
    def fake_open_stream(url: str, *args: Any, **kwargs: Any) -> Iterator[Any]:
        calls.append(url)
        yield FakeStreamingResponse([csv_text.encode("utf-8")])

    monkeypatch.setattr(salaries_agent, "open_h1b_stream", fake_open_stream)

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
    stored = ingest_h1b(db, h1b_url, cache_dir=tmp_path / "cache")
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
    stored_again = ingest_h1b(db, h1b_url, cache_dir=tmp_path / "cache")
    assert stored_again == 0
    assert len(calls) == 1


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
        return FakeResponse(json_data=bls_payload), url

    monkeypatch.setattr(salaries_agent, "safe_get", fake_safe_get)
    monkeypatch.setattr(
        salaries_agent,
        "open_h1b_stream",
        lambda *args, **kwargs: contextlib.nullcontext(
            FakeStreamingResponse([csv_text.encode("utf-8")])
        ),
    )
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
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
