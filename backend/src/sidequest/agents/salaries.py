"""Free salary benchmarks & disclosures agent.

Collects and normalizes compensation data from:
1. Ashby public job boards (`includeCompensation=true`)
2. Opt-in US DOL H-1B LCA disclosures (stream-filtered CSV/XLSX)
3. BLS OEWS Public Data API v2 national percentiles for SOC 15-1252 (Software Developers)
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
import contextlib
import csv
import io
import math
from pathlib import Path
import re
from typing import Any
import urllib.parse

import httpx
import openpyxl

from ..config import Settings
from ..db import DB, now
from ..net import UA, UnsafeURL, safe_get, vetted_ip

SCHEMA = """
CREATE TABLE IF NOT EXISTS salaries (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,          -- 'ashby' | 'h1b'
    source_ref TEXT,
    company TEXT NOT NULL,
    title TEXT NOT NULL,
    location TEXT,
    city TEXT,
    state TEXT,
    currency TEXT NOT NULL DEFAULT 'USD',
    min_yearly INTEGER NOT NULL,
    max_yearly INTEGER NOT NULL,
    mid_yearly INTEGER NOT NULL,
    raw_unit TEXT,
    fetched_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_salaries_source ON salaries(source);
CREATE INDEX IF NOT EXISTS idx_salaries_company ON salaries(company);

CREATE TABLE IF NOT EXISTS salaries_bls (
    soc_code TEXT PRIMARY KEY,
    soc_title TEXT NOT NULL,
    year INTEGER NOT NULL,
    p10 INTEGER,
    p25 INTEGER,
    p50 INTEGER,
    p75 INTEGER,
    p90 INTEGER,
    mean INTEGER,
    employment INTEGER,
    fetched_at TEXT NOT NULL
);
"""

UNIT_FACTORS: dict[str, int] = {
    "year": 1,
    "yearly": 1,
    "annual": 1,
    "yr": 1,
    "1 year": 1,
    "month": 12,
    "monthly": 12,
    "mo": 12,
    "1 month": 12,
    "bi-weekly": 26,
    "biweekly": 26,
    "bi_weekly": 26,
    "week": 52,
    "weekly": 52,
    "wk": 52,
    "1 week": 52,
    "hour": 2080,
    "hourly": 2080,
    "hr": 2080,
    "1 hour": 2080,
}

BLS_OEWS_DATATYPES: dict[str, str] = {
    "01": "employment",
    "04": "mean",
    "11": "p10",
    "12": "p25",
    "13": "p50",
    "14": "p75",
    "15": "p90",
}

SOC_TITLES: dict[str, str] = {
    "15-1252": "Software Developers",
}

DEFAULT_ROLE_KEYWORDS: list[str] = [
    "software engineer",
    "forward deployed",
    "ai engineer",
    "machine learning engineer",
]

_ASHBY_URL_RE = re.compile(r"https?://jobs\.ashbyhq\.com/([^/?#]+)", re.IGNORECASE)
_COMP_RANGE_DOLLAR_RE = re.compile(
    r"\$\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*([kK])?"
    r"(?:\s*(?:[-–—]|to)\s*\$?\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*([kK])?)?"
)
_COMP_RANGE_PLAIN_RE = re.compile(
    r"(\d+(?:,\d{3})*(?:\.\d+)?)\s*([kK])"
    r"(?:\s*(?:[-–—]|to)\s*\$?\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*([kK])?)?"
)


def ensure_schema(db: DB) -> None:
    """Create the salaries and salaries_bls tables and indexes idempotently."""
    for stmt in SCHEMA.split(";"):
        sql = stmt.strip()
        if sql:
            db.run(sql)


def normalize_to_yearly(amount: float | int | str, unit: str | None = "year") -> int:
    """Convert a wage amount and pay interval unit into an annualized integer amount."""
    if isinstance(amount, bool) or amount is None:
        raise ValueError(f"Invalid wage amount: {amount!r}")
    if isinstance(amount, str):
        cleaned = amount.strip().replace("$", "").replace(",", "").strip()
        if not cleaned:
            raise ValueError(f"Empty wage amount: {amount!r}")
        try:
            val = float(cleaned)
        except ValueError as exc:
            raise ValueError(f"Unparseable wage amount: {amount!r}") from exc
    elif isinstance(amount, (int, float)):
        val = float(amount)
    else:
        raise ValueError(f"Unsupported wage amount type: {type(amount)!r}")

    if math.isnan(val) or math.isinf(val) or val <= 0:
        raise ValueError(f"Wage amount must be positive: {amount!r}")

    norm_unit = (unit or "year").strip().lower()
    if norm_unit not in UNIT_FACTORS:
        raise ValueError(f"Unknown wage unit: {unit!r}")

    return int(round(val * UNIT_FACTORS[norm_unit]))


def discover_ashby_boards(db: DB, settings: Settings | None = None) -> list[str]:
    """Return deduplicated sorted Ashby board slugs from settings and stored postings."""
    slugs: set[str] = set()
    if settings is not None:
        configured = settings["ashby_boards"]
        if isinstance(configured, list):
            for item in configured:
                if isinstance(item, str) and item.strip():
                    slugs.add(item.strip())

    rows = db.all(
        "SELECT id, board, company, url FROM postings WHERE board = 'ashby' OR url LIKE '%jobs.ashbyhq.com/%'"
    )
    for row in rows:
        url = row.get("url") or ""
        m = _ASHBY_URL_RE.search(url)
        if m:
            slugs.add(m.group(1).strip())
            continue
        if row.get("board") == "ashby":
            comp = (row.get("company") or "").strip().lower().replace(" ", "")
            if comp:
                slugs.add(comp)

    return sorted(slugs)


def _iter_ashby_components(compensation: dict[str, Any]) -> Iterator[dict[str, Any]]:
    summary_comps = compensation.get("summaryComponents")
    if isinstance(summary_comps, list):
        for comp in summary_comps:
            if isinstance(comp, dict):
                yield comp

    tiers = compensation.get("compensationTiers")
    if isinstance(tiers, list):
        for tier in tiers:
            if not isinstance(tier, dict):
                continue
            tier_comps = tier.get("components")
            if not isinstance(tier_comps, list):
                tier_comps = tier.get("summaryComponents")
            if isinstance(tier_comps, list):
                for comp in tier_comps:
                    if isinstance(comp, dict):
                        yield comp
            else:
                yield tier


def _extract_structured_ashby_comp(compensation: dict[str, Any]) -> tuple[int, int, str, str] | None:
    for comp in _iter_ashby_components(compensation):
        comp_type = comp.get("compensationType")
        if comp_type not in ("Salary", "BaseSalary", None):
            continue
        min_v = comp.get("minValue")
        max_v = comp.get("maxValue")
        if min_v is None and max_v is None:
            continue
        if min_v is None or min_v == "":
            min_v = max_v
        if max_v is None or max_v == "":
            max_v = min_v
        raw_unit = str(comp.get("interval") or comp.get("format") or "year")
        currency = str(comp.get("currencyCode") or comp.get("currency") or "USD").strip() or "USD"
        try:
            min_yearly = normalize_to_yearly(min_v, raw_unit)
            max_yearly = normalize_to_yearly(max_v, raw_unit)
        except ValueError:
            continue
        if max_yearly < min_yearly:
            continue
        return min_yearly, max_yearly, currency, raw_unit
    return None


def _infer_unit_from_summary(text: str) -> str:
    lower = text.lower()
    if "hour" in lower or "/hr" in lower or " hr" in lower:
        return "hour"
    if "month" in lower or "/mo" in lower:
        return "month"
    if "bi-week" in lower or "biweek" in lower:
        return "bi-weekly"
    if "week" in lower or "/wk" in lower:
        return "week"
    return "year"


def _extract_string_ashby_comp(compensation: dict[str, Any]) -> tuple[int, int, str, str] | None:
    for field in ("scrapeableCompensationSalarySummary", "compensationTierSummary"):
        raw = compensation.get(field)
        if not isinstance(raw, str) or not raw.strip():
            continue
        m = _COMP_RANGE_DOLLAR_RE.search(raw) or _COMP_RANGE_PLAIN_RE.search(raw)
        if not m:
            continue
        lo_str, lo_k, hi_str, hi_k = m.group(1), m.group(2), m.group(3), m.group(4)
        try:
            lo_val = float(lo_str.replace(",", "")) * (1000.0 if lo_k else 1.0)
            if hi_str is not None:
                hi_val = float(hi_str.replace(",", "")) * (1000.0 if hi_k else 1.0)
            else:
                hi_val = lo_val
        except ValueError:
            continue
        raw_unit = _infer_unit_from_summary(raw)
        try:
            min_yearly = normalize_to_yearly(lo_val, raw_unit)
            max_yearly = normalize_to_yearly(hi_val, raw_unit)
        except ValueError:
            continue
        if max_yearly < min_yearly:
            continue
        return min_yearly, max_yearly, "USD", raw_unit
    return None


def parse_ashby_payload(slug: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Parse an Ashby job-board JSON payload into normalized salary record dicts."""
    jobs = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(jobs, list):
        return []

    company = (payload.get("organizationName") or slug).strip() or slug
    fetched = now()
    records: list[dict[str, Any]] = []

    for idx, job in enumerate(jobs):
        if not isinstance(job, dict):
            continue
        compensation = job.get("compensation")
        if not isinstance(compensation, dict):
            continue

        extracted = _extract_structured_ashby_comp(compensation)
        if extracted is None:
            extracted = _extract_string_ashby_comp(compensation)
        if extracted is None:
            continue

        min_yearly, max_yearly, currency, raw_unit = extracted
        if min_yearly <= 0 or max_yearly < min_yearly:
            continue

        job_id = job.get("id") or job.get("jobUrl") or f"job-{idx}"
        address = job.get("address")
        postal = address.get("postalAddress") if isinstance(address, dict) else None
        city = postal.get("addressLocality") if isinstance(postal, dict) else None
        state = postal.get("addressRegion") if isinstance(postal, dict) else None

        records.append(
            {
                "id": f"ashby:{slug}:{job_id}",
                "source": "ashby",
                "source_ref": job.get("jobUrl") or str(job_id),
                "company": company,
                "title": (job.get("title") or "").strip(),
                "location": job.get("location"),
                "city": city,
                "state": state,
                "currency": currency,
                "min_yearly": min_yearly,
                "max_yearly": max_yearly,
                "mid_yearly": (min_yearly + max_yearly) // 2,
                "raw_unit": raw_unit,
                "fetched_at": fetched,
            }
        )

    return records


def _upsert_salary_row(db: DB, rec: dict[str, Any]) -> None:
    db.run(
        """
        INSERT OR REPLACE INTO salaries (
            id, source, source_ref, company, title, location, city, state,
            currency, min_yearly, max_yearly, mid_yearly, raw_unit, fetched_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rec["id"],
        rec["source"],
        rec.get("source_ref"),
        rec["company"],
        rec["title"],
        rec.get("location"),
        rec.get("city"),
        rec.get("state"),
        rec.get("currency", "USD"),
        rec["min_yearly"],
        rec["max_yearly"],
        rec["mid_yearly"],
        rec.get("raw_unit"),
        rec.get("fetched_at") or now(),
    )


def ingest_ashby_board(db: DB, slug: str) -> int:
    """Fetch one Ashby job board with compensation enabled and upsert compensated rows."""
    ensure_schema(db)
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true"
    resp, _ = safe_get(url)
    records = parse_ashby_payload(slug, resp.json())
    for rec in records:
        _upsert_salary_row(db, rec)
    return len(records)


def target_role_keywords(db: DB, settings: Settings | None = None) -> list[str]:
    """Derive lowercase job-title filter keywords from settings, goal, and profile."""
    if settings is not None:
        configured = settings["h1b_keywords"]
        if isinstance(configured, list):
            cleaned = [str(k).strip().lower() for k in configured if str(k).strip()]
            if cleaned:
                return cleaned

    goal = db.get_json("goal", default={}) or {}
    profile = db.get_json("profile", default={}) or {}

    raw_parts: list[str] = []
    if isinstance(goal, dict) and goal.get("target_role"):
        raw_parts.append(str(goal["target_role"]))
    if isinstance(profile, dict):
        if profile.get("current_role"):
            raw_parts.append(str(profile["current_role"]))
        if profile.get("headline"):
            raw_parts.append(str(profile["headline"]))

    if not raw_parts:
        return list(DEFAULT_ROLE_KEYWORDS)

    keywords: list[str] = []
    seen: set[str] = set()

    def _add(kw: str) -> None:
        k = kw.strip().lower()
        if len(k) >= 3 and k not in seen:
            seen.add(k)
            keywords.append(k)

    for text in raw_parts:
        for part in re.split(r"[/,;()]+", text):
            token = part.strip().lower()
            if len(token) < 3:
                continue
            _add(token)
            words = set(token.split())
            if "fde" in words:
                _add("forward deployed")
                _add("software engineer")
                _add("ai engineer")
            if "forward deployed" in token:
                _add("forward deployed")
            if "ai" in words or "artificial intelligence" in token:
                _add("ai engineer")
            if "ml" in words or "machine learning" in token:
                _add("machine learning engineer")
            if "swe" in words or "sde" in words:
                _add("software engineer")

    return keywords or list(DEFAULT_ROLE_KEYWORDS)


def default_cache_dir() -> Path:
    """Return the default cache directory for H-1B downloads."""
    return Path.home() / ".sidequest" / "cache" / "h1b"


def get_cache_dir(cache_dir: Path | None = None) -> Path:
    """Return and create the target cache directory."""
    p = cache_dir or default_cache_dir()
    p.mkdir(parents=True, exist_ok=True)
    return p


def validate_dol_url(url: str) -> str:
    """Validate that the URL is HTTPS, hosted on dol.gov or *.dol.gov, and has a vetted IP.

    Returns the vetted public IP string or raises UnsafeURL.
    """
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme or "").lower() != "https":
        raise UnsafeURL(f"H-1B URL must be HTTPS: {url}")
    hostname = (parsed.hostname or "").lower().rstrip(".")
    if not hostname or not (hostname == "dol.gov" or hostname.endswith(".dol.gov")):
        raise UnsafeURL(f"H-1B URL must be on dol.gov or *.dol.gov: {url}")
    return vetted_ip(url)


@contextlib.contextmanager
def open_h1b_stream(
    url: str,
    hops: int = 5,
    timeout: float = 60.0,
    headers: dict[str, str] | None = None,
) -> Iterator[Any]:
    """Stream a vetted dol.gov URL with IP pinning, SSRF protection, and redirect validation."""
    current_url = url
    with httpx.Client(timeout=timeout, follow_redirects=False) as client:
        for _ in range(hops):
            ip = validate_dol_url(current_url)
            u = urllib.parse.urlsplit(current_url)
            host_ip = f"[{ip}]" if ":" in ip else ip
            port = f":{u.port}" if u.port else ""
            req_headers = {"Host": (u.hostname or "") + port, **UA}
            if headers:
                for k, v in headers.items():
                    for existing_k in list(req_headers.keys()):
                        if existing_k.lower() == k.lower():
                            del req_headers[existing_k]
                    req_headers[k] = v
            req = client.build_request(
                "GET",
                u._replace(netloc=host_ip + port).geturl(),
                headers=req_headers,
                extensions={"sni_hostname": u.hostname},
            )
            resp = client.send(req, stream=True)
            if resp.is_redirect and resp.headers.get("location"):
                current_url = urllib.parse.urljoin(current_url, resp.headers["location"])
                resp.close()
                continue
            try:
                yield resp
            finally:
                resp.close()
            return
        raise UnsafeURL("too many redirects")


def download_h1b_file(
    url: str,
    *,
    cache_dir: Path | None = None,
    timeout: float = 60.0,
    hops: int = 5,
) -> Path:
    """Stream-download an H-1B disclosure file to disk cache with same-size resume check."""
    validate_dol_url(url)

    parsed = urllib.parse.urlsplit(url)
    raw_name = Path(urllib.parse.unquote(parsed.path)).name
    if not raw_name or ".." in raw_name or "/" in raw_name or "\\" in raw_name:
        raise UnsafeURL(f"Invalid filename in URL: {url}")

    suffix = Path(raw_name).suffix.lower()
    if suffix not in (".csv", ".xlsx"):
        raise UnsafeURL(f"Unsupported file format '{suffix}', expected .csv or .xlsx: {url}")

    target_cache_dir = get_cache_dir(cache_dir)
    dest_path = target_cache_dir / raw_name

    with open_h1b_stream(url, hops=hops, timeout=timeout) as resp:
        if hasattr(resp, "raise_for_status"):
            resp.raise_for_status()

        cl_val: str | None = None
        resp_headers = getattr(resp, "headers", {}) or {}
        for k, v in resp_headers.items():
            if str(k).lower() == "content-length":
                cl_val = str(v).strip()
                break

        # Same-size resume check:
        # If dest_path exists, size > 0, and Content-Length matches exactly,
        # return dest_path immediately without iterating resp.iter_bytes().
        if (
            dest_path.exists()
            and dest_path.stat().st_size > 0
            and cl_val is not None
            and cl_val.isdigit()
            and int(cl_val) == dest_path.stat().st_size
        ):
            return dest_path

        part_path = dest_path.with_suffix(dest_path.suffix + ".part")
        bytes_written = 0
        try:
            with open(part_path, "wb") as f:
                try:
                    chunks = resp.iter_bytes(chunk_size=65536)
                except TypeError:
                    chunks = resp.iter_bytes()
                for chunk in chunks:
                    if chunk:
                        f.write(chunk)
                        bytes_written += len(chunk)

            if cl_val is not None and cl_val.isdigit():
                expected_len = int(cl_val)
                if bytes_written != expected_len:
                    if part_path.exists():
                        part_path.unlink()
                    raise IOError(
                        f"Incomplete download for {url}: expected {expected_len} bytes, got {bytes_written}"
                    )

            part_path.replace(dest_path)
        except Exception:
            if part_path.exists():
                try:
                    part_path.unlink()
                except OSError:
                    pass
            raise

    return dest_path


def iter_h1b_file(path: Path) -> Iterator[dict[str, str]]:
    """Stream-iterate uppercased dict rows directly from a cached CSV or XLSX file on disk."""
    ext = path.suffix.lower()
    if ext == ".csv":
        with open(path, "r", encoding="utf-8-sig", errors="replace", newline="") as f:
            reader = csv.DictReader(f)
            for raw_row in reader:
                if not raw_row or all(v is None or str(v).strip() == "" for v in raw_row.values()):
                    continue
                yield {
                    str(k).strip().upper(): ("" if v is None else str(v).strip())
                    for k, v in raw_row.items()
                    if k is not None and str(k).strip()
                }
    elif ext == ".xlsx":
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            ws = wb.active
            if ws is None:
                return
            rows_iter = ws.iter_rows(values_only=True)
            header_row = None
            for row in rows_iter:
                if row and any(v is not None and str(v).strip() != "" for v in row):
                    header_row = row
                    break
            if not header_row:
                return
            headers = [str(h).strip().upper() if h is not None else "" for h in header_row]
            for row in rows_iter:
                if not row or all(v is None or str(v).strip() == "" for v in row):
                    continue
                yield {
                    k: ("" if v is None else str(v).strip())
                    for k, v in zip(headers, row)
                    if k
                }
        finally:
            wb.close()
    else:
        raise ValueError(f"Unsupported file format '{ext}' for file {path}")


def _iter_h1b_rows(source: Path | str | Any, url: str = "") -> Iterator[dict[str, str]]:
    """Compatibility wrapper that iterates rows from disk or delegated source."""
    if isinstance(source, (Path, str)):
        yield from iter_h1b_file(Path(source))
        return
    if hasattr(source, "suffix") or (isinstance(source, str) and Path(source).exists()):
        yield from iter_h1b_file(Path(source))
        return
    raise ValueError(f"Expected file Path for disk-backed iteration, got {type(source)}")


def ingest_h1b(
    db: DB,
    url: str,
    *,
    settings: Settings | None = None,
    force: bool = False,
    cache_dir: Path | None = None,
) -> int:
    """Download and stream-filter an H-1B LCA disclosure CSV or XLSX file once."""
    ensure_schema(db)
    validate_dol_url(url)
    ingested = db.get_json("h1b_ingested_urls", default=[])
    if not isinstance(ingested, list):
        ingested = []
    if url in ingested and not force:
        return 0

    cached_file = download_h1b_file(url, cache_dir=cache_dir)
    keywords = target_role_keywords(db, settings)
    fetched = now()
    stored = 0

    for idx, row in enumerate(iter_h1b_file(cached_file)):
        status = (row.get("CASE_STATUS") or row.get("STATUS") or "").strip().upper()
        if status != "CERTIFIED":
            continue

        title = (row.get("JOB_TITLE") or "").strip()
        if not title:
            continue
        title_lower = title.lower()
        if not any(kw in title_lower for kw in keywords):
            continue

        company = (row.get("EMPLOYER_NAME") or row.get("EMPLOYER_BUSINESS_NAME") or "").strip()
        if not company:
            continue

        wage_from = (row.get("WAGE_RATE_OF_PAY_FROM") or row.get("WAGE_FROM") or "").strip()
        wage_to = (row.get("WAGE_RATE_OF_PAY_TO") or row.get("WAGE_TO") or "").strip()
        unit = (row.get("WAGE_UNIT_OF_PAY") or row.get("PW_UNIT_OF_PAY") or "Year").strip() or "Year"

        try:
            min_yearly = normalize_to_yearly(wage_from, unit)
        except ValueError:
            continue

        if not wage_to or wage_to in ("0", "0.0", "0.00", "-", "N/A", "NA"):
            max_yearly = min_yearly
        else:
            try:
                max_yearly = normalize_to_yearly(wage_to, unit)
            except ValueError:
                max_yearly = min_yearly

        if max_yearly < min_yearly:
            max_yearly = min_yearly

        city = (row.get("WORKSITE_CITY") or row.get("EMPLOYER_CITY") or "").strip()
        state = (row.get("WORKSITE_STATE") or row.get("EMPLOYER_STATE") or "").strip()
        case_number = (row.get("CASE_NUMBER") or row.get("LCA_CASE_NUMBER") or f"row-{idx}").strip()
        location = f"{city}, {state}".strip(", ").strip()

        _upsert_salary_row(
            db,
            {
                "id": f"h1b:{case_number}",
                "source": "h1b",
                "source_ref": case_number,
                "company": company,
                "title": title,
                "location": location or None,
                "city": city or None,
                "state": state or None,
                "currency": "USD",
                "min_yearly": min_yearly,
                "max_yearly": max_yearly,
                "mid_yearly": (min_yearly + max_yearly) // 2,
                "raw_unit": unit,
                "fetched_at": fetched,
            },
        )
        stored += 1

    if url not in ingested:
        ingested.append(url)
    db.set_json("h1b_ingested_urls", ingested)
    return stored


def fetch_bls_oews(
    db: DB,
    soc_code: str = "15-1252",
    *,
    settings: Settings | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Fetch and cache national BLS OEWS wage percentiles for a SOC code."""
    ensure_schema(db)
    if not force:
        cached = db.one("SELECT * FROM salaries_bls WHERE soc_code = ?", soc_code)
        if cached is not None:
            return cached

    soc_digits = soc_code.replace("-", "").strip()
    series_map = {
        f"OEUN0000000000000{soc_digits}{dt}": field
        for dt, field in BLS_OEWS_DATATYPES.items()
    }

    custom_url = settings["bls_api_url"] if settings is not None else None
    if custom_url:
        urls = [str(custom_url)]
    else:
        urls = [f"https://api.bls.gov/publicAPI/v2/timeseries/data/{sid}" for sid in series_map]

    parsed_fields: dict[str, int] = {}
    latest_year = 0

    for url in urls:
        resp, _ = safe_get(url)
        payload = resp.json()
        if not isinstance(payload, dict):
            continue
        results = payload.get("Results") or payload.get("results") or payload
        series_list = results.get("series") if isinstance(results, dict) else None
        if not isinstance(series_list, list):
            continue

        for series in series_list:
            if not isinstance(series, dict):
                continue
            sid = str(series.get("seriesID") or series.get("seriesId") or "").strip()
            field = series_map.get(sid) or BLS_OEWS_DATATYPES.get(sid[-2:])
            if not field:
                continue

            data_entries = series.get("data")
            if not isinstance(data_entries, list):
                continue

            best_entry_year = -1
            best_val: int | None = None
            for entry in data_entries:
                if not isinstance(entry, dict):
                    continue
                raw_val = str(entry.get("value", "")).strip().replace(",", "").replace("$", "")
                if not raw_val or raw_val in ("-", "*", "N/A", "NA"):
                    continue
                try:
                    val = int(round(float(raw_val)))
                    yr = int(entry.get("year", 0))
                except (TypeError, ValueError):
                    continue
                if yr > best_entry_year:
                    best_entry_year = yr
                    best_val = val

            if best_val is not None:
                parsed_fields[field] = best_val
                if best_entry_year > latest_year:
                    latest_year = best_entry_year

        if all(f in parsed_fields for f in BLS_OEWS_DATATYPES.values()):
            break

    soc_title = SOC_TITLES.get(soc_code, soc_code)
    fetched = now()
    db.run(
        """
        INSERT OR REPLACE INTO salaries_bls (
            soc_code, soc_title, year, p10, p25, p50, p75, p90, mean, employment, fetched_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        soc_code,
        soc_title,
        latest_year,
        parsed_fields.get("p10"),
        parsed_fields.get("p25"),
        parsed_fields.get("p50"),
        parsed_fields.get("p75"),
        parsed_fields.get("p90"),
        parsed_fields.get("mean"),
        parsed_fields.get("employment"),
        fetched,
    )
    row = db.one("SELECT * FROM salaries_bls WHERE soc_code = ?", soc_code)
    assert row is not None
    return row


def compute_percentiles(values: list[int]) -> dict[str, int | None]:
    """Compute sample size n, min, p10, p25, p50, p75, p90, max, and mean."""
    if not values:
        return {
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

    vals = sorted(int(v) for v in values)
    n = len(vals)

    def _quantile(q: float) -> int:
        pos = q * (n - 1)
        lo = int(pos)
        hi = min(lo + 1, n - 1)
        return int(round(vals[lo] + (pos - lo) * (vals[hi] - vals[lo])))

    return {
        "n": n,
        "min": vals[0],
        "p10": _quantile(0.10),
        "p25": _quantile(0.25),
        "p50": _quantile(0.50),
        "p75": _quantile(0.75),
        "p90": _quantile(0.90),
        "max": vals[-1],
        "mean": int(round(sum(vals) / n)),
    }


def query_salary_rows(
    db: DB,
    *,
    source: str | None = None,
    company: str | None = None,
    title_query: str | None = None,
    state: str | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Query salaries table with optional filters."""
    ensure_schema(db)
    clauses: list[str] = []
    params: list[Any] = []

    if source:
        clauses.append("source = ?")
        params.append(source.strip())
    if company:
        clauses.append("LOWER(company) LIKE ?")
        params.append(f"%{company.strip().lower()}%")
    if title_query:
        clauses.append("LOWER(title) LIKE ?")
        params.append(f"%{title_query.strip().lower()}%")
    if state:
        clauses.append("LOWER(state) = LOWER(?)")
        params.append(state.strip())

    where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"SELECT * FROM salaries{where_sql} ORDER BY mid_yearly DESC, id ASC"
    if limit is not None:
        sql += " LIMIT ?"
        params.append(int(limit))
    return db.all(sql, *params)


def aggregate_salaries(
    db: DB,
    *,
    source: str | None = None,
    company: str | None = None,
    title_query: str | None = None,
    state: str | None = None,
) -> dict[str, Any]:
    """Compute overall, per-source, and per-company salary percentiles plus BLS benchmark."""
    ensure_schema(db)
    rows = query_salary_rows(
        db,
        source=source,
        company=company,
        title_query=title_query,
        state=state,
    )
    all_mids = [int(r["mid_yearly"]) for r in rows]
    overall = compute_percentiles(all_mids)

    source_buckets: dict[str, list[int]] = defaultdict(list)
    company_buckets: dict[str, list[int]] = defaultdict(list)
    for r in rows:
        mid = int(r["mid_yearly"])
        source_buckets[str(r["source"])].append(mid)
        company_buckets[str(r["company"])].append(mid)

    by_source = {
        src: compute_percentiles(mids)
        for src, mids in sorted(source_buckets.items())
    }
    by_company = sorted(
        (
            {"company": comp, **compute_percentiles(mids)}
            for comp, mids in company_buckets.items()
        ),
        key=lambda item: (-int(item["n"] or 0), str(item["company"])),
    )

    bls_benchmark = db.one("SELECT * FROM salaries_bls WHERE soc_code = ?", "15-1252")
    return {
        **overall,
        "by_source": by_source,
        "by_company": by_company,
        "bls_benchmark": bls_benchmark,
    }


def summarize_by_group(
    db: DB,
    group_by: str = "company",
    *,
    source: str | None = None,
    title_query: str | None = None,
    min_n: int = 1,
) -> dict[str, Any]:
    """Group salary records by company, source, state, or title and return percentile summaries."""
    if group_by not in ("company", "source", "state", "title"):
        raise ValueError(f"Invalid group_by field: {group_by!r}")

    ensure_schema(db)
    rows = query_salary_rows(db, source=source, title_query=title_query)
    buckets: dict[str, list[int]] = defaultdict(list)
    for r in rows:
        key = str(r.get(group_by) or "").strip() or "Unknown"
        buckets[key].append(int(r["mid_yearly"]))

    groups: list[dict[str, Any]] = []
    for key, vals in buckets.items():
        if len(vals) < min_n:
            continue
        groups.append({"key": key, **compute_percentiles(vals)})

    groups.sort(key=lambda g: (-int(g["n"] or 0), -int(g["p50"] or 0), str(g["key"])))
    total_n = sum(int(g["n"] or 0) for g in groups)
    return {
        "n": total_n,
        "group_by": group_by,
        "groups": groups,
    }


def run(db: DB, settings: Settings) -> str:
    """Execute the daily salaries pipeline stage."""
    ensure_schema(db)

    for slug in discover_ashby_boards(db, settings):
        try:
            ingest_ashby_board(db, slug)
        except (Exception, UnsafeURL):  # noqa: BLE001
            continue

    if bool(settings["h1b_enabled"]) and settings["h1b_url"]:
        try:
            ingest_h1b(db, str(settings["h1b_url"]), settings=settings)
        except (Exception, UnsafeURL):  # noqa: BLE001
            pass

    if settings["bls_enabled"] is not False:
        try:
            fetch_bls_oews(db, settings=settings)
        except (Exception, UnsafeURL):  # noqa: BLE001
            pass

    agg = aggregate_salaries(db)
    ashby_n = agg["by_source"].get("ashby", {}).get("n", 0)
    h1b_n = agg["by_source"].get("h1b", {}).get("n", 0)
    bls_p50 = (agg.get("bls_benchmark") or {}).get("p50")
    return f"salaries: n={agg['n']} (ashby={ashby_n}, h1b={h1b_n}), p50={agg['p50']}, bls_p50={bls_p50}"
