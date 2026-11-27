"""Subprocess isolation helpers for CLI-backed model providers.

Every CLI invocation runs in a fresh empty temporary working directory with a
scrubbed environment, prompt written to stdin and immediately closed, a new
session/process group so timeouts kill the entire tree, and ANSI stripped from
stdout and stderr.
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import time
import tempfile
from collections.abc import Iterable

from .base import ProviderError

# Matches CSI, OSC, and 2-byte ESC sequences.
_ANSI_RE = re.compile(
    r"\x1B(?:"
    r"\[[0-?]*[ -/]*[@-~]"
    r"|\][^\x07\x1B]*(?:\x07|\x1B\\)"
    r"|[@-Z\\-_]"
    r")"
)

# Minimal safe environment keys always forwarded when present.
_BASE_ENV_KEYS = (
    "PATH",
    "HOME",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TMPDIR",
    "TEMP",
    "TMP",
    "USER",
    "LOGNAME",
    "SHELL",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_STATE_HOME",
    "XDG_CACHE_HOME",
)

# Auth and CLI config directory variables permitted across CLI adapters.
_AUTH_ENV_KEYS = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "CLAUDE_CONFIG_DIR",
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
    "CLAUDE_CODE_USE_FOUNDRY",
    "GEMINI_API_KEY",
    "GEMINI_CLI_HOME",
)


class ProcessTimeoutError(ProviderError, TimeoutError):
    """Raised when an isolated subprocess exceeds its hard timeout."""


def strip_ansi(text: str) -> str:
    """Remove ANSI escape sequences from subprocess output."""
    if not text:
        return ""
    return _ANSI_RE.sub("", text)


def build_scrubbed_env(extra_env_keys: Iterable[str] = ()) -> dict[str, str]:
    """Build a minimal environment keeping only safe runtime, auth, and config vars."""
    env: dict[str, str] = {}
    allowed = set(_BASE_ENV_KEYS) | set(_AUTH_ENV_KEYS) | set(extra_env_keys)
    for key, val in os.environ.items():
        if key in allowed or key.startswith("GOOGLE_"):
            env[key] = val
    env["NO_COLOR"] = "1"
    env["TERM"] = "dumb"
    return env


def _kill_process_group(proc: subprocess.Popen[str]) -> None:
    """Terminate the entire process group started by `start_new_session=True`."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except OSError:
        try:
            proc.kill()
        except OSError:
            pass


def run_isolated(
    argv: list[str],
    stdin_text: str,
    timeout_s: int = 300,
    extra_env_keys: Iterable[str] = (),
) -> tuple[int, str, str]:
    """Run `argv` in a fresh empty temp dir with a scrubbed environment.

    Writes `stdin_text` to stdin then closes it, kills the entire process group
    on timeout, strips ANSI codes, and returns `(returncode, stdout, stderr)`.
    """
    if not argv:
        raise ValueError("argv must not be empty")

    env = build_scrubbed_env(extra_env_keys)

    with tempfile.TemporaryDirectory(prefix="sidequest-iso-") as empty_cwd:
        try:
            proc = None
            for attempt in range(3):
                try:
                    proc = subprocess.Popen(
                        argv,
                        cwd=empty_cwd,
                        env=env,
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        start_new_session=True,
                    )
                    break
                except (FileNotFoundError, OSError) as exc_try:
                    # A CLI that is updating itself can vanish or be half-written for a moment; wait and look again.
                    if attempt == 2 or (not isinstance(exc_try, FileNotFoundError) and exc_try.errno not in (8, 26)):
                        raise
                    time.sleep(3)
        except FileNotFoundError as exc:
            raise ProviderError(f"CLI executable not found: {argv[0]}") from exc
        except OSError as exc:
            raise ProviderError(f"Failed to launch {argv[0]}: {exc}") from exc

        try:
            stdout, stderr = proc.communicate(input=stdin_text, timeout=timeout_s)
        except subprocess.TimeoutExpired as exc:
            _kill_process_group(proc)
            try:
                proc.communicate(timeout=5)
            except Exception:
                pass
            raise ProcessTimeoutError(
                f"Command timed out after {timeout_s}s: {argv[0]}"
            ) from exc

        return proc.returncode, strip_ansi(stdout or ""), strip_ansi(stderr or "")
