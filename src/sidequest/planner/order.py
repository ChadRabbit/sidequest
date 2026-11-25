"""Deterministic topological ordering of modules with cycle breaking."""

from __future__ import annotations

from collections import deque
import heapq

from ..models import Module

_CERT_CATEGORIES = frozenset({"certification", "license"})


def _is_ancestor(ancestor: str, node: str, deps: dict[str, set[str]]) -> bool:
    """Return True if `ancestor` is already a prerequisite (direct or transitive) of `node`."""
    visited: set[str] = set()
    queue: deque[str] = deque(deps.get(node, ()))
    while queue:
        curr = queue.popleft()
        if curr == ancestor:
            return True
        if curr not in visited:
            visited.add(curr)
            queue.extend(deps.get(curr, ()))
    return False


def _find_cycle_edge_into_min(
    nodes: list[str],
    deps: dict[str, set[str]],
) -> tuple[str, str] | None:
    """Find a cycle and return (pred, target) where target is the lexicographically
    smallest module id in the cycle and pred -> target is the cycle edge entering target
    (i.e. pred is in deps[target]).
    """
    adj: dict[str, list[str]] = {u: [] for u in nodes}
    for v in nodes:
        for u in deps[v]:
            adj[u].append(v)
    for u in nodes:
        adj[u].sort()

    for start in nodes:
        # BFS from `start` using only nodes >= `start` so that `start` is guaranteed
        # to be the lexicographically smallest id in any cycle found.
        queue: deque[str] = deque([start])
        visited: set[str] = {start}
        parent: dict[str, str] = {}
        found_pred: str | None = None

        while queue and found_pred is None:
            curr = queue.popleft()
            for nxt in adj[curr]:
                if nxt < start:
                    continue
                if nxt == start:
                    found_pred = curr
                    break
                if nxt not in visited:
                    visited.add(nxt)
                    parent[nxt] = curr
                    queue.append(nxt)

        if found_pred is not None:
            return (found_pred, start)

    return None


def order_modules(modules: list[Module]) -> list[str]:
    """Order modules topologically with deterministic cycle breaking.

    Cycle breaking: drop the prerequisite edge into the lexicographically smallest id
    in the cycle.
    Soft rule: a certification/license module goes after every other non-certification
    module that shares one of its skills when no conflicting explicit dependency exists.
    Tie-breaking among ready modules: must before nice, non-certification before
    certification/license, higher posting_count first, lower reaches first, then id.
    """
    if not modules:
        return []

    by_id: dict[str, Module] = {m.id: m for m in modules}
    sorted_ids = sorted(by_id.keys())

    # deps[v] holds prerequisites u of v (edges u -> v entering v).
    # Self-dependencies (u == v) are 1-node cycles into v and are dropped immediately.
    deps: dict[str, set[str]] = {
        m_id: {d for d in by_id[m_id].depends_on if d in by_id and d != m_id}
        for m_id in sorted_ids
    }

    while True:
        edge = _find_cycle_edge_into_min(sorted_ids, deps)
        if edge is None:
            break
        pred, target = edge
        deps[target].discard(pred)

    # Soft dependency rule: certification/license modules come after non-cert modules
    # that share at least one skill, provided no explicit dependency conflicts.
    for cert_id in sorted_ids:
        cert_mod = by_id[cert_id]
        if cert_mod.category not in _CERT_CATEGORIES:
            continue
        cert_skills = set(cert_mod.skills)
        if not cert_skills:
            continue
        for other_id in sorted_ids:
            if other_id == cert_id:
                continue
            other_mod = by_id[other_id]
            if other_mod.category in _CERT_CATEGORIES:
                continue
            if not (cert_skills & set(other_mod.skills)):
                continue
            if other_id in deps[cert_id]:
                continue
            if not _is_ancestor(cert_id, other_id, deps):
                deps[cert_id].add(other_id)

    in_deg: dict[str, int] = {u: len(deps[u]) for u in sorted_ids}
    dependents: dict[str, list[str]] = {u: [] for u in sorted_ids}
    for v in sorted_ids:
        for u in deps[v]:
            dependents[u].append(v)

    def _priority(m_id: str) -> tuple[int, int, int, int, str]:
        m = by_id[m_id]
        return (
            0 if m.must else 1,
            1 if m.category in _CERT_CATEGORIES else 0,
            -int(m.posting_count),
            int(m.reaches),
            m.id,
        )

    heap: list[tuple[tuple[int, int, int, int, str], str]] = []
    for u in sorted_ids:
        if in_deg[u] == 0:
            heapq.heappush(heap, (_priority(u), u))

    ordered: list[str] = []
    while heap:
        _, u = heapq.heappop(heap)
        ordered.append(u)
        for v in dependents[u]:
            in_deg[v] -= 1
            if in_deg[v] == 0:
                heapq.heappush(heap, (_priority(v), v))

    return ordered
