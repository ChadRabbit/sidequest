"""Deterministic topological ordering of modules with cycle breaking."""

from __future__ import annotations

from collections import deque
import heapq

from ..models import Module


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
    Tie-breaking among ready modules: must before nice, then reaches (ascending Level),
    then id (lexicographically ascending).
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

    in_deg: dict[str, int] = {u: len(deps[u]) for u in sorted_ids}
    dependents: dict[str, list[str]] = {u: [] for u in sorted_ids}
    for v in sorted_ids:
        for u in deps[v]:
            dependents[u].append(v)

    def _priority(m_id: str) -> tuple[int, int, str]:
        m = by_id[m_id]
        return (0 if m.must else 1, int(m.reaches), m.id)

    heap: list[tuple[tuple[int, int, str], str]] = []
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
