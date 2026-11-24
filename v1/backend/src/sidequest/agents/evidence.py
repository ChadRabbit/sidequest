"""Evidence agent: what has this person actually built and debugged recently?

Collects two kinds of raw evidence, without the LLM:
  - git repos under `repo_roots` with commits in the last `evidence_days`
  - Claude Code session logs under `session_roots` modified in the same window
Then the LLM turns digests into SkillClaims with a concrete proof for each.
"""

from __future__ import annotations

import json
import subprocess
import time
from collections import Counter
from pathlib import Path

from ..config import Settings
from ..db import DB, now
from ..llm import LLM
from ..schemas import LEVEL_SCORE, SkillClaims

SKIP_DIRS = {"node_modules", ".venv", "venv", "dist", "build", ".next", "__pycache__"}
EXT_LANG = {
    ".py": "Python", ".ts": "TypeScript", ".tsx": "TypeScript/React", ".js": "JavaScript", ".jsx": "React",
    ".go": "Go", ".rs": "Rust", ".java": "Java", ".kt": "Kotlin", ".sql": "SQL", ".sh": "Shell",
    ".swift": "Swift", ".rb": "Ruby", ".css": "CSS", ".html": "HTML", ".ipynb": "Notebook",
}


def _git(repo: Path, *args: str) -> str:
    out = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=60)
    return out.stdout.strip() if out.returncode == 0 else ""


def find_repos(roots: list[str], max_depth: int = 2) -> list[Path]:
    found: list[Path] = []
    for root in roots:
        base = Path(root).expanduser()
        if not base.exists():
            continue
        stack = [(base, 0)]
        while stack:
            d, depth = stack.pop()
            if (d / ".git").exists():
                found.append(d)
                continue
            if depth >= max_depth:
                continue
            try:
                for child in d.iterdir():
                    if child.is_dir() and not child.name.startswith(".") and child.name not in SKIP_DIRS:
                        stack.append((child, depth + 1))
            except PermissionError:
                continue
    return sorted(found)


def repo_digest(repo: Path, days: int) -> str | None:
    log = _git(repo, "log", f"--since={days}.days", "--pretty=format:%ad %s", "--date=short", "-n", "40")
    if not log:
        return None
    files = _git(repo, "ls-files").splitlines()
    langs = Counter(EXT_LANG[Path(f).suffix] for f in files if Path(f).suffix in EXT_LANG)
    has_tests = any("test" in f.lower() for f in files)
    has_ci = any(f.startswith(".github/workflows") for f in files)
    readme = ""
    for name in ("README.md", "readme.md"):
        p = repo / name
        if p.exists():
            readme = p.read_text(errors="ignore")[:600]
            break
    return (
        f"REPO {repo}\nlanguages: {dict(langs.most_common(6))}\nfiles: {len(files)} | tests: {has_tests} | CI: {has_ci}\n"
        f"recent commits:\n{log}\nREADME start:\n{readme}"
    )


def session_digest(path: Path) -> str | None:
    prompts: list[str] = []
    tools: Counter = Counter()
    cwd = ""
    try:
        with path.open(errors="ignore") as fh:
            for line in fh:
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                cwd = cwd or ev.get("cwd", "")
                msg = ev.get("message") or {}
                content = msg.get("content")
                if ev.get("type") == "user" and isinstance(content, str) and len(prompts) < 12:
                    if not content.startswith("<"):  # skip command/system wrappers
                        prompts.append(content[:280].replace("\n", " "))
                elif ev.get("type") == "assistant" and isinstance(content, list):
                    for block in content:
                        if isinstance(block, dict) and block.get("type") == "tool_use":
                            tools[block.get("name", "?")] += 1
    except OSError:
        return None
    if not prompts:
        return None
    return (
        f"SESSION {path.stem} (cwd {cwd})\ntools used: {dict(tools.most_common(8))}\n"
        "what the user asked for:\n- " + "\n- ".join(prompts)
    )


def recent_sessions(roots: list[str], days: int, limit: int = 40) -> list[Path]:
    cutoff = time.time() - days * 86400
    paths: list[Path] = []
    for root in roots:
        base = Path(root).expanduser()
        if base.exists():
            paths += [p for p in base.glob("*/*.jsonl") if p.stat().st_mtime >= cutoff and p.stat().st_size > 2000]
    paths.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return paths[:limit]


def collect(db: DB, settings: Settings) -> list[dict]:
    """Raw collection, no LLM. Returns evidence rows that are new or changed."""
    days = int(settings["evidence_days"])
    changed = []
    items = [("repo", str(r), repo_digest(r, days)) for r in find_repos(settings["repo_roots"])]
    items += [("session", p.stem, session_digest(p)) for p in recent_sessions(settings["session_roots"], days)]
    for source, ref, summary in items:
        if not summary:
            continue
        old = db.one("SELECT summary FROM evidence WHERE ref=?", ref)
        if old and old["summary"] == summary:
            continue
        db.run(
            "INSERT INTO evidence(source,ref,summary,collected_at) VALUES(?,?,?,?) "
            "ON CONFLICT(ref) DO UPDATE SET summary=excluded.summary, collected_at=excluded.collected_at",
            source, ref, summary, now(),
        )
        changed.append({"source": source, "ref": ref, "summary": summary})
    return changed


SYSTEM = (
    "You assess a software engineer's real skills from evidence of their own work: git repos and "
    "AI-coding-agent session logs. Only claim a skill when the evidence shows it being used. Levels: "
    "exposure = touched it once; working = used it to ship something; strong = repeated, non-trivial use "
    "(design decisions, debugging, tests). Directing an AI agent to build something counts as working "
    "knowledge only when the prompts show the person making the technical decisions. Use common skill names "
    "(e.g. 'Python', 'FastAPI', 'RAG', 'LLM evals', 'Web scraping', 'MCP', 'CI/CD', 'System design'). "
    "Give each claim one concrete proof and the source_ref (repo path or session id) it came from."
)


def infer_skills(db: DB, llm: LLM, items: list[dict], batch: int = 8) -> int:
    """LLM pass over changed evidence; merges into the skills table keeping the highest level."""
    n = 0
    for i in range(0, len(items), batch):
        chunk = "\n\n---\n\n".join(it["summary"] for it in items[i : i + batch])
        claims = llm.structured(SYSTEM, f"Evidence:\n\n{chunk}", SkillClaims, effort="medium").claims
        for c in claims:
            if c.level == "none":
                continue
            row = db.one("SELECT level FROM skills WHERE lower(skill)=lower(?)", c.skill)
            if row and LEVEL_SCORE[row["level"]] >= LEVEL_SCORE[c.level]:
                continue
            db.run(
                "INSERT INTO skills(skill,level,evidence,source_ref,updated_at) VALUES(?,?,?,?,?) "
                "ON CONFLICT(skill) DO UPDATE SET level=excluded.level, evidence=excluded.evidence, "
                "source_ref=excluded.source_ref, updated_at=excluded.updated_at",
                c.skill, c.level, c.evidence, c.source_ref, now(),
            )
            n += 1
    return n
