"""Baseline network analytics over the station graph (Sprint 05, objective 5).

Pure Python on integer-indexed adjacency lists: the graph is a few thousand
stations and tens of thousands of edges, so no graph library is needed (and
none may be added without consent, AGENTS.md).

Everything is computed on the *station* graph with parallel edges (one per
mode) collapsed, weighted by average daily trips where the feed provides
service calendars and by feed-wide trip count otherwise.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterator

import polars as pl

TOP_CORRIDORS = 200

# Brandes is O(V*E) and this is pure Python: exact up to this many stations, a
# deterministic evenly-spaced sample of source pivots (scaled up) beyond it. The
# approximation is reported in `diagnostics`, never silent.
BETWEENNESS_EXACT_MAX_NODES = 2000
BETWEENNESS_SAMPLE_PIVOTS = 1000


def _weights(edges: pl.DataFrame) -> list[float]:
    if "avg_daily_trips" in edges.columns and edges["avg_daily_trips"].null_count() < edges.height:
        return edges["avg_daily_trips"].fill_null(0.0).to_list()
    return [float(t) for t in edges["trip_count"].to_list()]


def _pagerank(
    n: int, out: list[dict[int, float]], damping: float = 0.85, iterations: int = 100
) -> list[float]:
    if n == 0:
        return []
    rank = [1.0 / n] * n
    out_sum = [sum(neigh.values()) for neigh in out]
    for _ in range(iterations):
        dangling = sum(rank[u] for u in range(n) if out_sum[u] == 0)
        nxt = [(1.0 - damping + damping * dangling) / n] * n
        for u in range(n):
            if out_sum[u] == 0:
                continue
            share = damping * rank[u] / out_sum[u]
            for v, w in out[u].items():
                nxt[v] += share * w
        delta = sum(abs(a - b) for a, b in zip(nxt, rank, strict=True))
        rank = nxt
        if delta < 1e-10:
            break
    return rank


def _betweenness(
    n: int, adj: list[list[int]], exact_max_nodes: int = BETWEENNESS_EXACT_MAX_NODES
) -> tuple[list[float], int]:
    """Brandes' algorithm, unweighted (hop count), directed, normalised by
    (n-1)(n-2). Returns `(scores, pivots_used)`; `pivots_used < n` means the
    scores are a sampled approximation."""
    bc = [0.0] * n
    if n <= exact_max_nodes:
        sources = list(range(n))
    else:
        step = n / BETWEENNESS_SAMPLE_PIVOTS
        sources = sorted({int(i * step) for i in range(BETWEENNESS_SAMPLE_PIVOTS)})
    for s in sources:
        stack: list[int] = []
        preds: list[list[int]] = [[] for _ in range(n)]
        sigma = [0] * n
        sigma[s] = 1
        dist = [-1] * n
        dist[s] = 0
        queue = deque([s])
        while queue:
            v = queue.popleft()
            stack.append(v)
            for w in adj[v]:
                if dist[w] < 0:
                    dist[w] = dist[v] + 1
                    queue.append(w)
                if dist[w] == dist[v] + 1:
                    sigma[w] += sigma[v]
                    preds[w].append(v)
        delta = [0.0] * n
        while stack:
            w = stack.pop()
            for v in preds[w]:
                delta[v] += sigma[v] / sigma[w] * (1.0 + delta[w])
            if w != s:
                bc[w] += delta[w]
    scale = 1.0 / ((n - 1) * (n - 2)) if n > 2 else 1.0
    scale *= n / max(len(sources), 1)
    return [b * scale for b in bc], len(sources)


def _bfs(adj: list[list[int]], source: int) -> list[int]:
    """Hop distance from `source` to every node (-1 = unreachable)."""
    dist = [-1] * len(adj)
    dist[source] = 0
    queue = deque([source])
    while queue:
        v = queue.popleft()
        for w in adj[v]:
            if dist[w] < 0:
                dist[w] = dist[v] + 1
                queue.append(w)
    return dist


def _weak_components(n: int, out: list[dict[int, float]], inc: list[dict[int, float]]) -> list[int]:
    """Component label per node, numbered by descending size (0 = largest)."""
    label = [-1] * n
    sizes: list[int] = []
    for start in range(n):
        if label[start] >= 0:
            continue
        cid = len(sizes)
        label[start] = cid
        stack, size = [start], 0
        while stack:
            v = stack.pop()
            size += 1
            for w in (*out[v], *inc[v]):
                if label[w] < 0:
                    label[w] = cid
                    stack.append(w)
        sizes.append(size)
    order = sorted(range(len(sizes)), key=lambda c: (-sizes[c], c))
    rank = {c: i for i, c in enumerate(order)}
    return [rank[c] for c in label]


def _strong_components(n: int, adj: list[list[int]]) -> list[int]:
    """Kosaraju (iterative). Label per node, numbered by descending size."""
    order: list[int] = []
    seen = [False] * n
    for root in range(n):
        if seen[root]:
            continue
        seen[root] = True
        stack = [(root, iter(adj[root]))]
        while stack:
            v, it = stack[-1]
            for w in it:
                if not seen[w]:
                    seen[w] = True
                    stack.append((w, iter(adj[w])))
                    break
            else:
                order.append(v)
                stack.pop()
    reverse: list[list[int]] = [[] for _ in range(n)]
    for v in range(n):
        for w in adj[v]:
            reverse[w].append(v)
    label = [-1] * n
    sizes: list[int] = []
    for root in reversed(order):
        if label[root] >= 0:
            continue
        cid = len(sizes)
        label[root] = cid
        stack, size = [root], 0
        while stack:
            v = stack.pop()
            size += 1
            for w in reverse[v]:
                if label[w] < 0:
                    label[w] = cid
                    stack.append(w)
        sizes.append(size)
    ranked = sorted(range(len(sizes)), key=lambda c: (-sizes[c], c))
    rank = {c: i for i, c in enumerate(ranked)}
    return [rank[c] for c in label]


def validate_traversal(adj: list[list[int]], samples: int = 300) -> dict[str, int]:
    """Shortest-path sanity checks on deterministic samples (Sprint 05, obj. 5).

    * every sampled edge is exactly one hop (a self-evident property that fails
      if edges and adjacency ever disagree);
    * the triangle inequality holds on sampled triples: if a reaches b and b
      reaches c, then a reaches c in at most d(a,b)+d(b,c) hops.
    Returns counts; `violations` must be 0."""
    n = len(adj)
    edges = [(u, v) for u in range(n) for v in adj[u]]
    checked_edges = violations = checked_triples = 0
    if edges:
        step = max(len(edges) // samples, 1)
        for u, v in edges[::step][:samples]:
            checked_edges += 1
            if _bfs(adj, u)[v] != 1:
                violations += 1
    if n >= 3:
        step = max(n // samples, 1)
        picks = list(range(0, n, step))[:samples]
        for i in range(len(picks) - 2):
            a, b, c = picks[i], picks[i + 1], picks[i + 2]
            dab, dbc, dac = _bfs(adj, a)[b], _bfs(adj, b)[c], _bfs(adj, a)[c]
            if dab >= 0 and dbc >= 0:
                checked_triples += 1
                if dac < 0 or dac > dab + dbc:
                    violations += 1
    return {
        "traversal_edges_checked": checked_edges,
        "traversal_triples_checked": checked_triples,
        "traversal_violations": violations,
    }


def articulation_points[Station: (str, int)](links: list[tuple[Station, Station]]) -> set[Station]:
    """Stations whose removal disconnects the undirected network (Tarjan,
    iterative)."""
    adj: dict[Station, set[Station]] = {}
    for a, b in links:
        if a != b:
            adj.setdefault(a, set()).add(b)
            adj.setdefault(b, set()).add(a)
    found: dict[Station, int] = {}
    low: dict[Station, int] = {}
    cut: set[Station] = set()
    for root in sorted(adj):
        if root in found:
            continue
        found[root] = low[root] = len(found)
        root_children = 0
        stack: list[tuple[Station, Station | None, Iterator[Station]]] = [
            (root, None, iter(sorted(adj[root])))
        ]
        while stack:
            v, parent, neighbours = stack[-1]
            for w in neighbours:
                if w not in found:
                    found[w] = low[w] = len(found)
                    root_children += v == root
                    stack.append((w, v, iter(sorted(adj[w]))))
                    break
                if w != parent:
                    low[v] = min(low[v], found[w])
            else:
                stack.pop()
                if parent is not None:
                    low[parent] = min(low[parent], low[v])
                    if parent != root and low[v] >= found[parent]:
                        cut.add(parent)
        if root_children > 1:
            cut.add(root)
    return cut


def compute_analytics(
    nodes: pl.DataFrame,
    edges: pl.DataFrame,
    transfers: pl.DataFrame | None = None,
    exact_max_nodes: int = BETWEENNESS_EXACT_MAX_NODES,
) -> tuple[pl.DataFrame, pl.DataFrame, dict[str, int]]:
    """`(node_metrics, busiest_corridors, info)`; `info` carries the run's
    diagnostics (component counts, traversal-check results, betweenness pivots).

    node_metrics: per station — `in_degree`/`out_degree` (distinct neighbouring
    stations), `degree` (undirected), `strength_in`/`strength_out` (summed
    weight), `pagerank`, `betweenness`.
    busiest_corridors: the top station pairs by weight, directions and modes
    combined."""
    ids = nodes["station_id"].to_list()
    index = {station: i for i, station in enumerate(ids)}
    n = len(ids)

    weights = _weights(edges)
    out: list[dict[int, float]] = [{} for _ in range(n)]
    inc: list[dict[int, float]] = [{} for _ in range(n)]
    pair_modes: dict[tuple[int, int], set[str]] = {}
    pair_trips: dict[tuple[int, int], int] = {}
    pair_weight: dict[tuple[int, int], float] = {}
    for src, tgt, mode, trips, w in zip(
        edges["source_station_id"],
        edges["target_station_id"],
        edges["mode"],
        edges["trip_count"],
        weights,
        strict=True,
    ):
        u, v = index[src], index[tgt]
        out[u][v] = out[u].get(v, 0.0) + w
        inc[v][u] = inc[v].get(u, 0.0) + w
        key = (min(u, v), max(u, v))
        pair_modes.setdefault(key, set()).add(mode)
        pair_trips[key] = pair_trips.get(key, 0) + trips
        pair_weight[key] = pair_weight.get(key, 0.0) + w

    adj = [list(neigh) for neigh in out]
    betweenness, pivots = _betweenness(n, adj, exact_max_nodes)

    # Connectivity is what a passenger can reach: riding edges *plus* walking
    # transfers (rail "Zürich HB" and tram "Zürich, Bahnhofquai/HB" are different
    # stations joined only by a transfer). Degree/centrality stay on riding edges.
    walk_out: list[dict[int, float]] = [dict(m) for m in out]
    walk_in: list[dict[int, float]] = [dict(m) for m in inc]
    if transfers is not None:
        for src, tgt in zip(
            transfers["source_station_id"], transfers["target_station_id"], strict=True
        ):
            u, v = index[src], index[tgt]
            walk_out[u].setdefault(v, 0.0)
            walk_in[v].setdefault(u, 0.0)
    ride_only = _weak_components(n, out, inc)
    weak = _weak_components(n, walk_out, walk_in)
    strong = _strong_components(n, [list(m) for m in walk_out])
    info = {
        "betweenness_pivots": pivots,
        "weak_components": (max(weak) + 1) if weak else 0,
        "weak_components_ride_only": (max(ride_only) + 1) if ride_only else 0,
        "strong_components": (max(strong) + 1) if strong else 0,
        "largest_weak_component_nodes": weak.count(0),
        **validate_traversal(adj),
    }
    metrics = pl.DataFrame(
        {
            "station_id": ids,
            "station_key": nodes["station_key"],
            "in_degree": pl.Series([len(m) for m in inc], dtype=pl.UInt32),
            "out_degree": pl.Series([len(m) for m in out], dtype=pl.UInt32),
            "degree": pl.Series(
                [len(set(out[i]) | set(inc[i])) for i in range(n)], dtype=pl.UInt32
            ),
            "strength_in": [float(sum(m.values())) for m in inc],
            "strength_out": [float(sum(m.values())) for m in out],
            "pagerank": _pagerank(n, out),
            "betweenness": betweenness,
            "weak_component": pl.Series(weak, dtype=pl.Int32),
            "strong_component": pl.Series(strong, dtype=pl.Int32),
        }
    )

    names = nodes["station_name"].to_list()
    top = sorted(pair_weight, key=lambda k: (-pair_weight[k], k))[:TOP_CORRIDORS]
    corridors = pl.DataFrame(
        {
            "station_a_id": [ids[a] for a, _ in top],
            "station_b_id": [ids[b] for _, b in top],
            "station_a_name": [names[a] for a, _ in top],
            "station_b_name": [names[b] for _, b in top],
            "weight": [pair_weight[k] for k in top],
            "trip_count": pl.Series([pair_trips[k] for k in top], dtype=pl.Int64),
            "modes": [",".join(sorted(pair_modes[k])) for k in top],
        },
        schema_overrides={"weight": pl.Float64},
    )
    return metrics, corridors, info
