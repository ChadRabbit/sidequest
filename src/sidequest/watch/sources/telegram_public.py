"""Public Telegram channel web-preview collector (`https://t.me/s/<channel>`)."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from lxml import html as lxml_html

from ...db import Store, now
from ...fetch import polite
from ...models import WatchItem, WatchSource
from ._common import first_external_url, parse_datetime, sha256_id


def _normalize_channel(target: str) -> str:
    raw = (target or "").strip()
    if not raw:
        return ""
    if raw.startswith(("http://", "https://")):
        u = urlparse(raw)
        parts = [p for p in (u.path or "").split("/") if p]
        if len(parts) >= 2 and parts[0].lower() == "s":
            raw = parts[1]
        elif parts:
            raw = parts[0]
        else:
            return ""
    else:
        raw = re.sub(r"^(?:https?://)?(?:t\.me|telegram\.me)/(?:s/)?", "", raw, flags=re.IGNORECASE)
        raw = raw.lstrip("@").split("/", 1)[0]
    return re.sub(r"[^A-Za-z0-9_]", "", raw)


def _parse_views(raw: str) -> int:
    s = (raw or "").strip().upper().replace(",", "")
    if not s:
        return 0
    m = re.match(r"^(\d+(?:\.\d+)?)\s*([KM])?$", s)
    if not m:
        return 0
    val = float(m.group(1))
    suffix = m.group(2)
    if suffix == "K":
        val *= 1_000
    elif suffix == "M":
        val *= 1_000_000
    return int(val)


def collect(source: WatchSource, store: Store, *, limit: int = 20) -> list[WatchItem]:
    """Collect recent messages from a public Telegram channel preview if robots.txt allows."""
    if limit <= 0:
        return []
    channel = _normalize_channel(source.target)
    if not channel:
        source.state["status"] = "invalid_target"
        return []

    preview_url = f"https://t.me/s/{channel}"
    try:
        res = polite.fetch(preview_url, accept="text/html,application/xhtml+xml,*/*;q=0.8", store=store)
    except polite.CrawlDisallowed:
        source.state["status"] = "disallowed"
        return []
    except polite.Blocked as exc:
        source.state["status"] = "blocked"
        source.state["last_error"] = str(exc)
        return []
    except Exception as exc:
        source.state["status"] = "error"
        source.state["last_error"] = str(exc)
        return []

    if not (200 <= res.status < 400):
        source.state["status"] = f"http_{res.status}"
        return []

    if not res.text or not res.text.strip():
        source.state["status"] = "preview_disabled"
        return []

    try:
        doc = lxml_html.fromstring(res.text)
    except Exception:
        source.state["status"] = "parse_error"
        return []

    msg_nodes = doc.xpath("//div[contains(concat(' ', normalize-space(@class), ' '), ' tgme_widget_message ')]")
    if not msg_nodes:
        # Preview disabled (Telegram redirects /s/<ch> -> /<ch> or omits message widgets)
        source.state["status"] = "preview_disabled"
        return []

    fetched = now()
    parsed: list[WatchItem] = []

    for node in msg_nodes:
        data_post = (node.get("data-post") or "").strip()
        date_links = node.xpath(".//a[contains(@class, 'tgme_widget_message_date')]")
        msg_url = ""
        published_at = None
        if date_links:
            msg_url = (date_links[0].get("href") or "").strip()
            times = date_links[0].xpath(".//time/@datetime")
            if times:
                published_at = parse_datetime(str(times[0]))
        if not msg_url and data_post:
            msg_url = f"https://t.me/{data_post}"
        if not msg_url:
            continue

        text_nodes = node.xpath(".//*[contains(@class, 'tgme_widget_message_text')]")
        text_parts = [re.sub(r"\s+", " ", (tn.text_content() or "")).strip() for tn in text_nodes]
        text = "\n".join(p for p in text_parts if p).strip()

        # Outbound external links inside message text or link preview
        outbound = ""
        hrefs = node.xpath(
            ".//*[contains(@class, 'tgme_widget_message_text')]//a/@href"
            " | .//a[contains(@class, 'tgme_widget_message_link_preview')]/@href"
        )
        for href in hrefs:
            h = str(href).strip()
            if not h.startswith(("http://", "https://")):
                continue
            host = (urlparse(h).hostname or "").lower()
            if host in ("t.me", "telegram.me", "telegram.org"):
                continue
            outbound = h
            break
        if not outbound:
            outbound = first_external_url(text, exclude_hosts=("t.me", "telegram.me", "telegram.org"))

        if not text and not outbound:
            continue

        owner_nodes = node.xpath(".//*[contains(@class, 'tgme_widget_message_owner_name')]")
        author = (owner_nodes[0].text_content() or "").strip() if owner_nodes else channel
        views_nodes = node.xpath(".//*[contains(@class, 'tgme_widget_message_views')]")
        views = _parse_views(views_nodes[0].text_content() if views_nodes else "")

        first_line = text.splitlines()[0].strip() if text else outbound
        title = first_line[:120] if first_line else f"@{channel} post"

        parsed.append(
            WatchItem(
                id=sha256_id(f"{source.id}:tg:{data_post or msg_url}"),
                source_id=source.id,
                platform="telegram",
                author=author or channel,
                url=msg_url,
                canonical_url=outbound or msg_url,
                title=title,
                text=text or title,
                score=views,
                published_at=published_at,
                fetched_at=fetched,
            )
        )

    # Telegram web preview renders oldest -> newest; return newest first up to limit
    parsed.reverse()
    source.state["status"] = "ok"
    source.state.pop("last_error", None)
    return parsed[:limit]
