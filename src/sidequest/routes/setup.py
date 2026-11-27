"""Setup routes for UX v3: local API key persistence (.env 0600) and loopback Ollama model discovery."""

from __future__ import annotations

import os
from pathlib import Path
import re
import secrets
from typing import Literal
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, Query
import httpx
from pydantic import BaseModel

from ..db import home

router = APIRouter(prefix="/api")

_PROVIDER_ENV_MAP: dict[str, str] = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai_compat": "OPENAI_API_KEY",
}

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_DEFAULT_OLLAMA_BASE = "http://127.0.0.1:11434"
_OLLAMA_TIMEOUT_S = 3.0
_MAX_KEY_LEN = 300

# Optional httpx transport override for offline tests (never touches live network).
_ollama_transport: httpx.BaseTransport | None = None


class SaveProviderKeyRequest(BaseModel):
    provider: Literal["anthropic", "openai_compat"]
    key: str


def _validate_api_key(key: str) -> None:
    """Validate API key shape without ever echoing the secret value."""
    if not key or len(key) > _MAX_KEY_LEN:
        raise HTTPException(
            status_code=400,
            detail="API key must be non-empty and at most 300 characters.",
        )
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in key):
        raise HTTPException(
            status_code=400,
            detail="API key must not contain spaces, newlines, or control characters.",
        )


def _write_env_var_atomic(env_path: Path, env_name: str, value: str) -> None:
    """Atomically write/update `env_name=value` in `env_path` with mode 0600, keeping other lines."""
    existing_lines: list[str] = []
    if env_path.is_file():
        existing_lines = env_path.read_text(encoding="utf-8").splitlines()

    key_pat = re.compile(rf"^\s*(?:export\s+)?{re.escape(env_name)}\s*=")
    new_lines: list[str] = []
    replaced = False
    for line in existing_lines:
        if key_pat.match(line):
            if not replaced:
                new_lines.append(f"{env_name}={value}")
                replaced = True
            # Drop duplicate definitions of the same variable.
        else:
            new_lines.append(line)
    if not replaced:
        new_lines.append(f"{env_name}={value}")

    payload = ("\n".join(new_lines) + "\n").encode("utf-8")
    tmp_path = env_path.parent / f".env.tmp.{secrets.token_hex(8)}"
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, env_path)
        os.chmod(env_path, 0o600)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _resolve_ollama_tags_url(base_url: str) -> str:
    """Validate that `base_url` points to a loopback host and return `<scheme>://<host>[:<port>]/api/tags`."""
    raw = (base_url or "").strip() or _DEFAULT_OLLAMA_BASE
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https"):
        raise HTTPException(status_code=400, detail="base_url must use http or https.")
    if parsed.username is not None or parsed.password is not None:
        raise HTTPException(status_code=400, detail="base_url must not include credentials.")

    host = (parsed.hostname or "").lower()
    if host not in _LOOPBACK_HOSTS:
        raise HTTPException(
            status_code=400,
            detail="Only loopback hosts (127.0.0.1, localhost, ::1) are allowed.",
        )

    try:
        port = parsed.port
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid port in base_url.") from exc

    formatted_host = f"[{host}]" if ":" in host else host
    netloc = f"{formatted_host}:{port}" if port is not None else formatted_host
    return f"{parsed.scheme}://{netloc}/api/tags"


@router.post("/providers/key")
def save_provider_key(body: SaveProviderKeyRequest) -> dict[str, object]:
    """Validate and save an API key to `SIDEQUEST_HOME/.env` (0600) and `os.environ`."""
    _validate_api_key(body.key)
    env_name = _PROVIDER_ENV_MAP[body.provider]
    env_path = home() / ".env"
    _write_env_var_atomic(env_path, env_name, body.key)
    os.environ[env_name] = body.key
    return {"ok": True, "env_name": env_name}


@router.get("/providers/ollama-models")
def list_ollama_models(
    base_url: str = Query(default=_DEFAULT_OLLAMA_BASE),
) -> dict[str, object]:
    """Query a loopback Ollama instance's `/api/tags` endpoint for installed models."""
    tags_url = _resolve_ollama_tags_url(base_url)

    client_kwargs: dict[str, object] = {
        "timeout": _OLLAMA_TIMEOUT_S,
        "follow_redirects": False,
    }
    if _ollama_transport is not None:
        client_kwargs["transport"] = _ollama_transport

    try:
        with httpx.Client(**client_kwargs) as client:  # type: ignore[arg-type]
            resp = client.get(tags_url)
    except httpx.HTTPError:
        return {"models": [], "reachable": False}

    if resp.status_code != 200:
        return {"models": [], "reachable": False}

    try:
        data = resp.json()
    except ValueError:
        return {"models": [], "reachable": False}

    raw_models = data.get("models") if isinstance(data, dict) else None
    if not isinstance(raw_models, list):
        return {"models": [], "reachable": False}

    names: list[str] = []
    for item in raw_models:
        if isinstance(item, dict) and item.get("name"):
            names.append(str(item["name"]))
        elif isinstance(item, str) and item.strip():
            names.append(item.strip())

    # Embedding/vision-only models cannot write or grade questions; keep them out of the picker.
    skip = ("embed", "bge-", "mxbai", "nomic", "rerank", "moondream", "llava", "minicpm-v")
    chat = [n for n in names if not any(tok in n.lower() for tok in skip)]
    return {"models": chat or names, "reachable": True}


class BrowserAccessRequest(BaseModel):
    accepted: bool
    terms_version: int


@router.get("/browser-access")
def get_browser_access() -> dict[str, object]:
    from ..fetch import reach

    return {"terms_version": reach.TERMS_VERSION, "enabled": reach.real_browser_enabled(), "chrome_found": reach.chrome_path() is not None}


@router.post("/browser-access")
def set_browser_access(body: BrowserAccessRequest) -> dict[str, object]:
    """Record (or withdraw) the user's consent to the real-Chrome page reader."""
    from ..fetch import reach

    if body.accepted and body.terms_version != reach.TERMS_VERSION:
        raise HTTPException(status_code=400, detail="Terms changed; reload and read them again.")
    reach.set_consent(body.accepted)
    return {"terms_version": reach.TERMS_VERSION, "enabled": reach.real_browser_enabled(), "chrome_found": reach.chrome_path() is not None}
