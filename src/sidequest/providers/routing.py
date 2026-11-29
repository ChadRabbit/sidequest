"""Per-role provider routing: research and assess tasks can use their own provider and model.

Roles are stored in `store.kv_get("provider_roles")` as {"research": ProviderConfig | None, "assess": ...}.
A null or missing role uses the main provider. Any task not listed here uses the main provider.
"""

from __future__ import annotations

from typing import TypeVar

from pydantic import BaseModel

from ..models import SearchHit
from .base import LLM

T = TypeVar("T", bound=BaseModel)

ROLE_TASKS: dict[str, frozenset[str]] = {
    "research": frozenset(
        {
            "discover_propose",
            "resource_fit",
            "outline_hours",
            "outline_depends",
            "extract_requirements",
            "canonicalise_skills",
            "claimed_skills",
            "watch_suggest",
            "watch_classify",
            "explore_directions",
        }
    ),
    "assess": frozenset(
        {
            "blocks_generate",
            "blocks_repair",
            "grade",
            "hint",
            "positioning",
            "skill_test_plan",
            "skill_test_next",
            "skill_test_grade",
            "skill_test_report",
        }
    ),
}

ROLES: tuple[str, ...] = tuple(ROLE_TASKS)


def role_for_task(task: str) -> str | None:
    """Return the role that owns `task`, or None when the main provider should handle it."""
    for role, tasks in ROLE_TASKS.items():
        if task in tasks:
            return role
    return None


class RoutedLLM(LLM):
    """LLM facade that sends each task to its role's LLM, falling back to the default LLM."""

    def __init__(self, default: LLM, roles: dict[str, LLM]) -> None:
        # Copy provider/store/prompt_version from the default so existing readers of those attributes keep working.
        super().__init__(default.provider, default.store, prompt_version=default.prompt_version)
        self.default = default
        self.roles: dict[str, LLM] = {role: llm for role, llm in roles.items() if llm is not None}

    def _pick(self, task: str) -> LLM:
        role = role_for_task(task)
        if role is None:
            return self.default
        return self.roles.get(role, self.default)

    def structured(self, system: str, prompt: str, schema: type[T], *, task: str) -> T:
        return self._pick(task).structured(system, prompt, schema, task=task)

    def text(self, system: str, prompt: str, *, task: str) -> str:
        return self._pick(task).text(system, prompt, task=task)

    def search(self, query: str, *, max_results: int = 8) -> list[SearchHit]:
        return self.roles.get("research", self.default).search(query, max_results=max_results)
