"""Package registry collector for PyPI and npm (latest version + yanked/deprecated flags)."""

from __future__ import annotations

import json
import re
from urllib.parse import urlparse

from ...db import Store, now
from ...fetch import polite
from ...models import WatchItem, WatchSource
from ._common import parse_datetime, sha256_id

_PYPI_URL_RE = re.compile(r"^/(?:project|pypi)/([^/]+)")
_NPM_WEB_RE = re.compile(r"^/package/(@[^/]+/[^/]+|[^/]+)")


def _parse_target(target: str) -> tuple[str, str]:
    """Return (ecosystem, package_name) where ecosystem is 'pypi' or 'npm'."""
    raw = (target or "").strip()
    if not raw:
        return "", ""
    if raw.startswith(("http://", "https://")):
        u = urlparse(raw)
        host = (u.hostname or "").lower()
        path = u.path or ""
        if host in ("pypi.org", "www.pypi.org"):
            m = _PYPI_URL_RE.match(path)
            return ("pypi", m.group(1)) if m else ("", "")
        if host in ("npmjs.com", "www.npmjs.com"):
            m = _NPM_WEB_RE.match(path)
            return ("npm", m.group(1)) if m else ("", "")
        if host == "registry.npmjs.org":
            pkg = path.strip("/")
            return ("npm", pkg) if pkg else ("", "")
        return "", ""
    if ":" in raw:
        eco, pkg = raw.split(":", 1)
        eco_l = eco.strip().lower()
        if eco_l in ("pypi", "npm") and pkg.strip():
            return eco_l, pkg.strip()
        return "", ""
    return "pypi", raw


def _collect_pypi(source: WatchSource, store: Store, pkg: str) -> list[WatchItem]:
    api_url = f"https://pypi.org/pypi/{pkg}/json"
    try:
        res = polite.fetch(api_url, accept="application/json", store=store)
    except Exception as exc:
        source.state["status"] = "error"
        source.state["last_error"] = str(exc)
        return []

    if not (200 <= res.status < 400):
        source.state["status"] = f"http_{res.status}"
        return []

    try:
        data = json.loads(res.text)
    except Exception as exc:
        source.state["status"] = "invalid_json"
        source.state["last_error"] = str(exc)
        return []

    info = data.get("info") if isinstance(data, dict) else {}
    if not isinstance(info, dict):
        info = {}

    name = str(info.get("name") or pkg)
    latest = str(info.get("version") or "")
    summary = str(info.get("summary") or "").strip()
    yanked = bool(info.get("yanked", False))
    yanked_reason = str(info.get("yanked_reason") or "").strip()
    classifiers = info.get("classifiers") or []
    inactive = any(isinstance(c, str) and "7 - Inactive" in c for c in classifiers)

    urls_list = data.get("urls") if isinstance(data, dict) else []
    releases = data.get("releases") if isinstance(data, dict) else {}
    latest_files = releases.get(latest) if isinstance(releases, dict) and latest else None
    file_entries = latest_files if isinstance(latest_files, list) and latest_files else (
        urls_list if isinstance(urls_list, list) else []
    )

    published_at = None
    if file_entries:
        yanked_files = [f for f in file_entries if isinstance(f, dict) and f.get("yanked")]
        if yanked_files and len(yanked_files) == len(file_entries):
            yanked = True
            if not yanked_reason:
                yanked_reason = str(yanked_files[0].get("yanked_reason") or "").strip()
        for f in file_entries:
            if isinstance(f, dict):
                ts = parse_datetime(f.get("upload_time_iso_8601") or f.get("upload_time"))
                if ts is not None and (published_at is None or ts > published_at):
                    published_at = ts

    prev_version = source.state.get("last_version")
    prev_yanked = source.state.get("last_yanked")
    prev_inactive = source.state.get("last_inactive")

    source.state["last_version"] = latest
    source.state["last_yanked"] = yanked
    source.state["last_inactive"] = inactive
    source.state["status"] = "ok"
    source.state.pop("last_error", None)

    if prev_version == latest and prev_yanked == yanked and prev_inactive == inactive:
        return []

    flags: list[str] = []
    if yanked:
        flags.append("yanked")
    if inactive:
        flags.append("deprecated/inactive")

    flag_suffix = f" ({', '.join(flags)})" if flags else ""
    title = f"PyPI {name} {latest}{flag_suffix}".strip()
    lines = [
        f"Package: {name} (PyPI)",
        f"Latest version: {latest}",
        f"Yanked: {'yes' if yanked else 'no'}",
        f"Deprecated: {'yes' if inactive else 'no'}",
    ]
    if yanked_reason:
        lines.append(f"Yanked reason: {yanked_reason}")
    if summary:
        lines.append(f"Summary: {summary}")

    project_url = str(info.get("package_url") or info.get("project_url") or f"https://pypi.org/project/{name}/")
    fetched = now()
    return [
        WatchItem(
            id=sha256_id(f"{source.id}:pypi:{latest}:yanked={yanked}:inactive={inactive}"),
            source_id=source.id,
            platform="pypi",
            author=str(info.get("author") or "pypi"),
            url=project_url,
            canonical_url=project_url,
            title=title,
            text="\n".join(lines),
            score=0,
            published_at=published_at,
            fetched_at=fetched,
        )
    ]


def _collect_npm(source: WatchSource, store: Store, pkg: str) -> list[WatchItem]:
    api_url = f"https://registry.npmjs.org/{pkg}"
    try:
        res = polite.fetch(api_url, accept="application/json", store=store)
    except Exception as exc:
        source.state["status"] = "error"
        source.state["last_error"] = str(exc)
        return []

    if not (200 <= res.status < 400):
        source.state["status"] = f"http_{res.status}"
        return []

    try:
        data = json.loads(res.text)
    except Exception as exc:
        source.state["status"] = "invalid_json"
        source.state["last_error"] = str(exc)
        return []

    if not isinstance(data, dict):
        source.state["status"] = "invalid_json"
        return []

    name = str(data.get("name") or pkg)
    dist_tags = data.get("dist-tags") if isinstance(data.get("dist-tags"), dict) else {}
    latest = str(dist_tags.get("latest") or "")
    versions = data.get("versions") if isinstance(data.get("versions"), dict) else {}
    latest_meta = versions.get(latest) if latest and isinstance(versions.get(latest), dict) else {}

    deprecated_raw = latest_meta.get("deprecated") or data.get("deprecated") or ""
    deprecated = bool(deprecated_raw)
    deprecated_msg = str(deprecated_raw).strip() if deprecated else ""
    description = str(latest_meta.get("description") or data.get("description") or "").strip()

    times = data.get("time") if isinstance(data.get("time"), dict) else {}
    published_at = parse_datetime(times.get(latest) or times.get("modified"))

    prev_version = source.state.get("last_version")
    prev_deprecated = source.state.get("last_deprecated")

    source.state["last_version"] = latest
    source.state["last_deprecated"] = deprecated
    source.state["status"] = "ok"
    source.state.pop("last_error", None)

    if prev_version == latest and prev_deprecated == deprecated:
        return []

    flag_suffix = " (deprecated)" if deprecated else ""
    title = f"npm {name} {latest}{flag_suffix}".strip()
    lines = [
        f"Package: {name} (npm)",
        f"Latest version: {latest}",
        f"Deprecated: {'yes' if deprecated else 'no'}",
    ]
    if deprecated_msg:
        lines.append(f"Deprecation notice: {deprecated_msg}")
    if description:
        lines.append(f"Description: {description}")

    pkg_url = f"https://www.npmjs.com/package/{name}"
    fetched = now()
    return [
        WatchItem(
            id=sha256_id(f"{source.id}:npm:{latest}:deprecated={deprecated}"),
            source_id=source.id,
            platform="npm",
            author="npm",
            url=pkg_url,
            canonical_url=pkg_url,
            title=title,
            text="\n".join(lines),
            score=0,
            published_at=published_at,
            fetched_at=fetched,
        )
    ]


def collect(source: WatchSource, store: Store, *, limit: int = 20) -> list[WatchItem]:
    """Collect latest version and yanked/deprecated status from PyPI or npm."""
    if limit <= 0:
        return []
    eco, pkg = _parse_target(source.target)
    if not eco or not pkg:
        source.state["status"] = "invalid_target"
        return []
    if eco == "pypi":
        return _collect_pypi(source, store, pkg)[:limit]
    return _collect_npm(source, store, pkg)[:limit]
