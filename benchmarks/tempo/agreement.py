# SPDX-License-Identifier: GPL-3.0-only
"""Unlabeled comparisons. No vote becomes a reference."""

from collections import Counter
from itertools import combinations

from .annotations import Record
from .baseline import METHODS, Method, Prediction
from .diagnostics import close
from .library import rank
from .metrics import Errors, Rate, errors, rate, ratio


def outside(method: Method, value: float) -> bool:
    if method == "soniccontour":
        return not 65 <= value < 196
    if method == "ellis":
        return not 15 <= value <= 15000
    return not (50 <= value <= 210 if method == "percival" else 40 <= value <= 208)


def clusters(votes: dict[Method, float]) -> list[tuple[Method, ...]]:
    ordered = sorted(votes, key=votes.__getitem__)
    for n in range(len(ordered), 0, -1):
        groups = [
            tuple(ordered[i : i + n])
            for i in range(len(ordered) - n + 1)
            if close(votes[ordered[i]], votes[ordered[i + n - 1]])
        ]
        if groups:
            return groups
    return []


class Pair(Record):
    absolute_bpm: float
    within_05: bool
    ratio: str


class Agreement(Record):
    item: str
    family: str
    available: int
    group_size: int
    groups: tuple[tuple[Method, ...], ...]
    unresolved: bool
    unanimous: bool
    alternative_match: bool | None
    pairs: dict[str, Pair]
    excerpts: dict[Method, Pair | None]
    reasons: tuple[str, ...]


def pair(a: float, b: float) -> Pair:
    return Pair(absolute_bpm=abs(a - b), within_05=close(a, b), ratio=ratio(b, a))


def agreement(
    item: str,
    family: str,
    predictions: dict[Method, Prediction],
    excerpts: dict[Method, Pair | None],
) -> Agreement:
    votes: dict[Method, float] = {
        m: p.catalog for m, p in predictions.items() if p.catalog is not None
    }
    groups = clusters(votes)
    size = len(groups[0]) if groups else 0
    peers = clusters({m: v for m, v in votes.items() if m != "soniccontour"})
    sc = predictions.get("soniccontour")
    match = None
    if sc and not sc.failure and len(peers) == 1 and len(peers[0]) >= 3:
        match = any(all(close(votes[m], v) for m in peers[0]) for v in sc.alternatives)
    pairs = {
        f"{a}/{b}": pair(votes[a], votes[b])
        for a, b in combinations(METHODS, 2)
        if a in votes and b in votes
    }
    reasons: list[str] = []
    if len(votes) < 3:
        reasons.append("insufficient")
    if len(groups) > 1:
        reasons.append("tie")
    if len(votes) > size:
        reasons.append("conflict")
    if len(votes) == 5 and size == 4 and len(groups) == 1:
        reasons.append("four-to-one")
    if any(p.ratio in ("half", "double") for p in pairs.values()):
        reasons.append("half-double")
    if any(p.ratio != "correct" for p in pairs.values()):
        reasons.append("strong")
    if (
        sc
        and (sc.quality or 0) >= 0.8
        and any(not p.within_05 and k.startswith("soniccontour/") for k, p in pairs.items())
    ):
        reasons.append("high-periodicity-conflict")
    if any(outside(m, v) for m, v in votes.items()):
        reasons.append("outside-search")
    if any(p and not p.within_05 for p in excerpts.values()):
        reasons.append("excerpt-drift")
    return Agreement(
        item=item,
        family=family,
        available=len(votes),
        group_size=size,
        groups=tuple(groups),
        unanimous=size == 5,
        unresolved=len(groups) > 1,
        alternative_match=match,
        pairs=pairs,
        excerpts=excerpts,
        reasons=tuple(reasons),
    )


class PairTotals(Record):
    coverage: Rate
    within_05: Rate
    absolute_bpm: Errors
    ratios: dict[str, int]


class Review(Record):
    selected: dict[str, tuple[str, ...]]
    shortfall: dict[str, int]
    unanimous_controls: int
    blind: tuple[str, ...]


def queue(rows: list[Agreement], seed: int) -> Review:
    chosen: set[str] = set()
    selected: dict[str, tuple[str, ...]] = {}
    controls = 0
    for reason in ("control", "half-double", "strong"):
        eligible = [
            r
            for r in rows
            if reason == "control"
            or (reason in r.reasons and (reason != "strong" or "half-double" not in r.reasons))
        ]
        items: list[str] = []
        for row in sorted(eligible, key=lambda r: (rank(seed, r.family), rank(seed, r.item))):
            if row.family in chosen:
                continue
            chosen.add(row.family)
            items.append(row.item)
            controls += int(reason == "control" and row.unanimous)
            if len(items) == 10:
                break
        selected[reason] = tuple(items)
    blind = tuple(
        sorted(
            (i for group in selected.values() for i in group),
            key=lambda i: rank(seed, "blind/" + i),
        )
    )
    return Review(
        selected=selected,
        shortfall={k: 10 - len(v) for k, v in selected.items()},
        unanimous_controls=controls,
        blind=blind,
    )


def totals(rows: list[Agreement], methods: tuple[Method, ...]) -> dict[str, PairTotals]:
    result: dict[str, PairTotals] = {}
    for a, b in combinations(methods, 2):
        key = f"{a}/{b}"
        pairs = [r.pairs[key] for r in rows if key in r.pairs]
        result[key] = PairTotals(
            coverage=rate(len(pairs), len(rows)),
            within_05=rate(sum(p.within_05 for p in pairs), len(pairs)),
            absolute_bpm=errors([p.absolute_bpm for p in pairs]),
            ratios=dict(Counter(p.ratio for p in pairs)),
        )
    return result
