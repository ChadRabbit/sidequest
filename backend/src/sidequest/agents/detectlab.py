"""Bot-detection transparency lab: inspects browser automation signals and HTTP headers exposed by local clients."""

from __future__ import annotations

import html
import json
import re
from collections.abc import Mapping

from pydantic import BaseModel, Field

from ..config import Settings
from ..db import DB, now

BOTD_CDN_URL = "https://cdn.jsdelivr.net/npm/@fingerprintjs/botd@1.9.1/dist/botd.esm.js"

SCHEMA = """
CREATE TABLE IF NOT EXISTS detectlab_reports (
  id INTEGER PRIMARY KEY,
  label TEXT NOT NULL,
  botd_bot INTEGER NOT NULL,
  botd_kind TEXT NOT NULL,
  webdriver INTEGER NOT NULL,
  headless_ua INTEGER NOT NULL,
  plugins_len INTEGER NOT NULL,
  languages_json TEXT NOT NULL,
  webgl_vendor TEXT NOT NULL,
  user_agent TEXT NOT NULL,
  signals_flagged INTEGER NOT NULL,
  flagged_reasons_json TEXT NOT NULL,
  raw_json TEXT NOT NULL,
  at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS detectlab_headers (
  id INTEGER PRIMARY KEY,
  label TEXT NOT NULL,
  method TEXT NOT NULL,
  headers_json TEXT NOT NULL,
  user_agent TEXT NOT NULL,
  has_accept_language INTEGER NOT NULL,
  has_sec_ch_ua INTEGER NOT NULL,
  at TEXT NOT NULL
);
"""

_HEADLESS_UA_RE = re.compile(r"headless|phantomjs|slimerjs", re.I)


def ensure_schema(db: DB) -> None:
    with db.conn() as c:
        c.executescript(SCHEMA)


class BrowserChecks(BaseModel):
    label: str = Field(min_length=1)
    botd_bot: bool = False
    botd_kind: str = ""
    webdriver: bool = False
    user_agent: str = ""
    headless_ua: bool | None = None
    plugins_len: int = 0
    languages: list[str] = Field(default_factory=list)
    webgl_vendor: str = ""


class ReportCard(BaseModel):
    id: int
    label: str
    botd_bot: bool
    botd_kind: str
    webdriver: bool
    headless_ua: bool
    plugins_len: int
    languages: list[str]
    webgl_vendor: str
    user_agent: str
    signals_flagged: int
    flagged_reasons: list[str]
    at: str


class HeaderEcho(BaseModel):
    id: int
    label: str
    method: str
    headers: dict[str, str]
    user_agent: str
    has_accept_language: bool
    has_sec_ch_ua: bool
    at: str


def evaluate_signals(checks: BrowserChecks) -> tuple[bool, list[str]]:
    is_headless_ua = (
        checks.headless_ua
        if checks.headless_ua is not None
        else bool(_HEADLESS_UA_RE.search(checks.user_agent))
    )
    reasons: list[str] = []
    if checks.botd_bot:
        reasons.append("botd")
    if checks.webdriver:
        reasons.append("navigator.webdriver")
    if is_headless_ua:
        reasons.append("headless_ua")
    if checks.plugins_len == 0:
        reasons.append("no_plugins")
    if len(checks.languages) == 0:
        reasons.append("no_languages")
    vendor_lower = checks.webgl_vendor.lower()
    if "swiftshader" in vendor_lower or "llvmpipe" in vendor_lower:
        reasons.append("software_webgl")
    return is_headless_ua, reasons


def _row_to_report_card(row: dict) -> ReportCard:
    return ReportCard(
        id=int(row["id"]),
        label=row["label"],
        botd_bot=bool(row["botd_bot"]),
        botd_kind=row["botd_kind"],
        webdriver=bool(row["webdriver"]),
        headless_ua=bool(row["headless_ua"]),
        plugins_len=int(row["plugins_len"]),
        languages=list(json.loads(row["languages_json"])),
        webgl_vendor=row["webgl_vendor"],
        user_agent=row["user_agent"],
        signals_flagged=int(row["signals_flagged"]),
        flagged_reasons=list(json.loads(row["flagged_reasons_json"])),
        at=row["at"],
    )


def _row_to_header_echo(row: dict) -> HeaderEcho:
    return HeaderEcho(
        id=int(row["id"]),
        label=row["label"],
        method=row["method"],
        headers=dict(json.loads(row["headers_json"])),
        user_agent=row["user_agent"],
        has_accept_language=bool(row["has_accept_language"]),
        has_sec_ch_ua=bool(row["has_sec_ch_ua"]),
        at=row["at"],
    )


def record_report(db: DB, checks: BrowserChecks) -> ReportCard:
    ensure_schema(db)
    is_headless_ua, reasons = evaluate_signals(checks)
    ts = now()
    raw_payload = checks.model_copy(update={"headless_ua": is_headless_ua}).model_dump_json()
    row_id = db.run(
        """
        INSERT INTO detectlab_reports (
          label, botd_bot, botd_kind, webdriver, headless_ua, plugins_len,
          languages_json, webgl_vendor, user_agent, signals_flagged,
          flagged_reasons_json, raw_json, at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        checks.label,
        int(checks.botd_bot),
        checks.botd_kind,
        int(checks.webdriver),
        int(is_headless_ua),
        checks.plugins_len,
        json.dumps(checks.languages),
        checks.webgl_vendor,
        checks.user_agent,
        len(reasons),
        json.dumps(reasons),
        raw_payload,
        ts,
    )
    return ReportCard(
        id=row_id,
        label=checks.label,
        botd_bot=checks.botd_bot,
        botd_kind=checks.botd_kind,
        webdriver=checks.webdriver,
        headless_ua=is_headless_ua,
        plugins_len=checks.plugins_len,
        languages=list(checks.languages),
        webgl_vendor=checks.webgl_vendor,
        user_agent=checks.user_agent,
        signals_flagged=len(reasons),
        flagged_reasons=reasons,
        at=ts,
    )


def record_headers(db: DB, label: str, method: str, headers: Mapping[str, str]) -> HeaderEcho:
    ensure_schema(db)
    norm: dict[str, str] = {str(k).lower(): str(v) for k, v in headers.items()}
    has_accept_language = "accept-language" in norm
    has_sec_ch_ua = "sec-ch-ua" in norm
    user_agent = norm.get("user-agent", "")
    ts = now()
    row_id = db.run(
        """
        INSERT INTO detectlab_headers (
          label, method, headers_json, user_agent,
          has_accept_language, has_sec_ch_ua, at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        label,
        method,
        json.dumps(norm),
        user_agent,
        int(has_accept_language),
        int(has_sec_ch_ua),
        ts,
    )
    return HeaderEcho(
        id=row_id,
        label=label,
        method=method,
        headers=norm,
        user_agent=user_agent,
        has_accept_language=has_accept_language,
        has_sec_ch_ua=has_sec_ch_ua,
        at=ts,
    )


def report_cards(db: DB, label: str | None = None) -> list[dict]:
    ensure_schema(db)
    if label is not None:
        label_rows = db.all(
            "SELECT DISTINCT label FROM ("
            "SELECT label FROM detectlab_reports WHERE label=? "
            "UNION "
            "SELECT label FROM detectlab_headers WHERE label=?"
            ") ORDER BY label",
            label,
            label,
        )
    else:
        label_rows = db.all(
            "SELECT DISTINCT label FROM ("
            "SELECT label FROM detectlab_reports "
            "UNION "
            "SELECT label FROM detectlab_headers"
            ") ORDER BY label"
        )

    cards: list[dict] = []
    for row in label_rows:
        lbl = row["label"]
        rep_count_row = db.one("SELECT count(*) AS n FROM detectlab_reports WHERE label=?", lbl)
        hdr_count_row = db.one("SELECT count(*) AS n FROM detectlab_headers WHERE label=?", lbl)
        latest_rep = db.one("SELECT * FROM detectlab_reports WHERE label=? ORDER BY id DESC LIMIT 1", lbl)
        latest_hdr = db.one("SELECT * FROM detectlab_headers WHERE label=? ORDER BY id DESC LIMIT 1", lbl)
        cards.append(
            {
                "label": lbl,
                "report_count": int(rep_count_row["n"]) if rep_count_row else 0,
                "header_echo_count": int(hdr_count_row["n"]) if hdr_count_row else 0,
                "latest_report": _row_to_report_card(latest_rep).model_dump() if latest_rep else None,
                "latest_headers": _row_to_header_echo(latest_hdr).model_dump() if latest_hdr else None,
            }
        )
    return cards


def render_page(label: str = "browser") -> str:
    safe_label = html.escape(label, quote=True)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Sidequest Bot-Detection Transparency Lab — {safe_label}</title>
</head>
<body data-label="{safe_label}">
  <h1>Bot-Detection Transparency Lab ({safe_label})</h1>
  <pre id="report-output">Running diagnostic checks...</pre>
  <script type="module">
    const BOTD_URL = "{BOTD_CDN_URL}";
    const label = document.body.dataset.label || "browser";

    async function runBotd() {{
      try {{
        const botdMod = await import(BOTD_URL);
        const agent = await botdMod.load();
        const res = await agent.detect();
        return {{ bot: Boolean(res && res.bot), botKind: (res && res.botKind) || "" }};
      }} catch (_err) {{
        return {{ bot: false, botKind: "unavailable" }};
      }}
    }}

    function readWebglVendor() {{
      try {{
        const canvas = document.createElement("canvas");
        const gl = canvas.getContext("webgl") || canvas.getContext("experimental-webgl");
        if (!gl) return "";
        const ext = gl.getExtension("WEBGL_debug_renderer_info");
        if (ext) {{
          return String(gl.getParameter(ext.UNMASKED_VENDOR_WEBGL) || "");
        }}
        return String(gl.getParameter(gl.VENDOR) || "");
      }} catch (_err) {{
        return "";
      }}
    }}

    async function runChecks() {{
      const botd = await runBotd();
      const ua = navigator.userAgent || "";
      const payload = {{
        label,
        botd_bot: Boolean(botd.bot),
        botd_kind: String(botd.botKind || ""),
        webdriver: Boolean(navigator.webdriver),
        user_agent: ua,
        headless_ua: /HeadlessChrome|Headless|PhantomJS|SlimerJS/i.test(ua),
        plugins_len: navigator.plugins ? navigator.plugins.length : 0,
        languages: Array.from(navigator.languages || []),
        webgl_vendor: readWebglVendor(),
      }};
      const resp = await fetch("/api/detectlab/report", {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify(payload),
      }});
      const data = await resp.json();
      document.getElementById("report-output").textContent = JSON.stringify(data, null, 2);
    }}

    runChecks();
  </script>
</body>
</html>
"""


def run(db: DB, settings: Settings | Mapping[str, object] | None = None) -> str:
    ensure_schema(db)
    labels_row = db.one(
        "SELECT count(*) AS n FROM ("
        "SELECT label FROM detectlab_reports "
        "UNION "
        "SELECT label FROM detectlab_headers"
        ")"
    )
    reports_row = db.one("SELECT count(*) AS n FROM detectlab_reports")
    echoes_row = db.one("SELECT count(*) AS n FROM detectlab_headers")
    labels = int(labels_row["n"]) if labels_row else 0
    reports = int(reports_row["n"]) if reports_row else 0
    echoes = int(echoes_row["n"]) if echoes_row else 0
    return f"detectlab: {labels} labels, {reports} reports, {echoes} header echoes"
