"""Provenance analysis and Y³-Axis system metrics.

Parses a text into logical components (one per sentence), links each component
to the earlier components whose terms it reuses, and scores the resulting graph.

Ported from the HVIL prototype's ProvenanceAnalyzer without spaCy or networkx.
Two changes from the prototype:
- Orphans are components with no links in or out. The prototype counted nodes
  unreachable from any root, which a forward-only graph can never contain.
- Gaps are acronyms that are never expanded and terms used before the sentence
  that defines them. The prototype's check could not fire, because "referenced"
  terms were by construction already introduced.

The four metric formulas are new (the prototype's were not available); the
weights for Q (0.35 / 0.25 / 0.20 / 0.20) are the prototype's.
"""

from __future__ import annotations

import math
import re
from collections import Counter

from pydantic import BaseModel

COMPONENT_TYPES = ("definition", "mechanism", "implication", "example", "claim")
_TYPE_PHRASES = {
    "definition": ("is a ", "is an ", " means ", "refers to", "is defined as"),
    "mechanism": ("works by", "functions through", "operates by", "process of", "by calculating", "step"),
    "implication": ("therefore", "thus", "this means", "consequently", "as a result", " so "),
    "example": ("for example", "such as", "for instance", "imagine", "e.g."),
}
_STOP = set("""
a about above after again against all also am an and any are as at be because been before being below
between both but by can could did do does doing down during each few for from further had has have
having he her here hers herself him himself his how i if in into is it its itself just me more most my
myself no nor not now of off on once only or other our ours ourselves out over own same she should so
some such than that the their theirs them themselves then there these they this those through to too
under until up very was we were what when where which while who whom why will with would you your
yours yourself yourselves one two first second each every like used use uses using make makes made
way ways called much many may might must also however thing things another
""".split())
_ACRONYM = re.compile(r"\b[A-Z]{2,6}s?\b")
_DEFINES = re.compile(
    r"^\s*(?:an?\s+|the\s+)?([A-Za-z][\w\- ]{1,60}?)\s+(?:is|are)\s+(?:an?|the)\s+|"
    r"^\s*(?:an?\s+|the\s+)?([A-Za-z][\w\- ]{1,60}?)\s+(?:means|refers to|is defined as)\s",
    re.I,
)


class Node(BaseModel):
    id: str
    text: str
    type: str
    dependencies: list[str]


class Gap(BaseModel):
    type: str  # undefined_acronym | used_before_defined
    component: str
    terms: list[str]


class Y3Metrics(BaseModel):
    cohesion: float
    complexity: float
    balance: float
    resilience: float
    overall_quality: float
    rating: str
    interpretation: str


class ProvenanceReport(BaseModel):
    nodes: list[Node]
    edges: list[tuple[str, str]]
    orphaned_components: list[str]
    connectivity_score: float
    logical_gaps: list[Gap]
    y3_metrics: Y3Metrics


def split_sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text.replace("\n", " \n ")).strip()
    parts = re.split(r"(?<=[.!?])\s+(?=[\"'(\[]?[A-Z0-9])", text)
    return [p.strip() for p in parts if len(p.strip()) > 1]


def _terms(sentence: str) -> set[str]:
    out = set()
    for w in re.findall(r"[A-Za-z][A-Za-z\-]+", sentence):
        lw = w.lower()
        if lw in _STOP or len(lw) < 4:
            continue
        out.add(lw[:-1] if lw.endswith("s") and not lw.endswith("ss") else lw)
    return out


def classify(sentence: str) -> str:
    s = f" {sentence.lower()} "
    for kind in ("definition", "mechanism", "implication", "example"):
        if any(p in s for p in _TYPE_PHRASES[kind]):
            return kind
    return "claim"


# ─── Graph helpers ────────────────────────────────────────────────────────────


def _components(n: int, edges: list[tuple[int, int]], removed: int | None = None) -> list[int]:
    """Sizes of weakly connected components, optionally with one node removed."""
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in edges:
        if removed in (a, b):
            continue
        parent[find(a)] = find(b)
    sizes = Counter(find(i) for i in range(n) if i != removed)
    return sorted(sizes.values(), reverse=True)


def _gini(values: list[int]) -> float:
    if not values or sum(values) == 0:
        return 1.0
    v = sorted(values)
    n = len(v)
    cum = sum((i + 1) * x for i, x in enumerate(v))
    return (2 * cum) / (n * sum(v)) - (n + 1) / n


# ─── Analysis ─────────────────────────────────────────────────────────────────


def analyze(text: str) -> ProvenanceReport:
    sentences = split_sentences(text)
    n = len(sentences)
    kinds = [classify(s) for s in sentences]
    terms = [_terms(s) for s in sentences]

    introduced_at: dict[str, int] = {}
    deps: list[set[int]] = [set() for _ in range(n)]
    for i, ts in enumerate(terms):
        for t in ts:
            if t in introduced_at:
                deps[i].add(introduced_at[t])
            else:
                introduced_at[t] = i
        if i > 0 and kinds[i] in ("implication", "example"):
            deps[i].add(i - 1)
    edges = sorted((j, i) for i in range(n) for j in deps[i])

    linked = {a for a, _ in edges} | {b for _, b in edges}
    orphans = [i for i in range(n) if i not in linked] if n > 1 else []
    connectivity = 1.0 - len(orphans) / n if n else 0.0

    nodes = [
        Node(id=f"comp-{i}", text=s if len(s) <= 160 else s[:157] + "...", type=kinds[i],
             dependencies=[f"comp-{j}" for j in sorted(deps[i])])
        for i, s in enumerate(sentences)
    ]
    return ProvenanceReport(
        nodes=nodes,
        edges=[(f"comp-{a}", f"comp-{b}") for a, b in edges],
        orphaned_components=[f"comp-{i}" for i in orphans],
        connectivity_score=round(connectivity, 3),
        logical_gaps=_gaps(sentences, text),
        y3_metrics=_metrics(n, edges, kinds),
    )


def _gaps(sentences: list[str], text: str) -> list[Gap]:
    gaps: list[Gap] = []
    expanded = {m.group(1) for m in re.finditer(r"\(([A-Z]{2,6})s?\)", text)}
    expanded |= {m.group(1) for m in re.finditer(r"\b([A-Z]{2,6})s?\s*\(", text)}
    seen_acronyms: set[str] = set()
    defined_at: dict[str, int] = {}
    for i, s in enumerate(sentences):
        m = _DEFINES.match(s)
        if m:
            defined_at.setdefault((m.group(1) or m.group(2)).strip().lower(), i)
    for i, s in enumerate(sentences):
        new = {a.rstrip("s") for a in _ACRONYM.findall(s)} - expanded - seen_acronyms - {"I", "OK", "AI"}
        if new:
            gaps.append(Gap(type="undefined_acronym", component=f"comp-{i}", terms=sorted(new)))
            seen_acronyms |= new
        early = [t for t, at in defined_at.items() if at > i and re.search(rf"\b{re.escape(t)}\b", s, re.I)]
        if early:
            gaps.append(Gap(type="used_before_defined", component=f"comp-{i}", terms=sorted(early)))
    return gaps


def _metrics(n: int, edges: list[tuple[int, int]], kinds: list[str]) -> Y3Metrics:
    if n == 0:
        return Y3Metrics(cohesion=0, complexity=0, balance=0, resilience=0, overall_quality=0,
                         rating="POOR", interpretation="No content to analyze.")
    if n == 1:
        return Y3Metrics(cohesion=1, complexity=0, balance=0, resilience=0, overall_quality=0.35,
                         rating="POOR", interpretation="A single statement has no structure to measure.")

    # Cohesion (integration): share of components in the largest connected body.
    cohesion = _components(n, edges)[0] / n

    # Complexity (sophistication): variety of component types, and how much each
    # dependent component builds on (2+ supports counts as fully built).
    counts = Counter(kinds)
    entropy = -sum((c / n) * math.log(c / n) for c in counts.values())
    type_variety = entropy / math.log(len(COMPONENT_TYPES))
    indeg = Counter(b for _, b in edges)
    dependents = [indeg[i] for i in range(n) if indeg[i] > 0]
    support = min(1.0, (sum(dependents) / len(dependents)) / 2) if dependents else 0.0
    complexity = 0.5 * type_variety + 0.5 * support

    # Balance (flow): how evenly support is spread. 1 - Gini of out-degree, so a
    # single sentence carrying everything scores low.
    outdeg = Counter(a for a, _ in edges)
    balance = 0.0 if not edges else 1.0 - _gini([outdeg[i] for i in range(n)])

    # Resilience (robustness): share of the rest that stays connected when the
    # most load-bearing component is removed.
    if not edges or n < 3:
        resilience = 0.0
    else:
        degree = Counter([a for a, _ in edges] + [b for _, b in edges])
        hub = degree.most_common(1)[0][0]
        resilience = _components(n, edges, removed=hub)[0] / (n - 1)

    q = 0.35 * cohesion + 0.25 * complexity + 0.20 * balance + 0.20 * resilience
    rating = "EXCELLENT" if q > 0.8 else "GOOD" if q > 0.6 else "ADEQUATE" if q > 0.4 else "POOR"
    weakest = min(
        [("cohesion", cohesion), ("complexity", complexity), ("balance", balance), ("resilience", resilience)],
        key=lambda kv: kv[1],
    )[0]
    advice = {
        "cohesion": "parts of the text do not connect to the main argument",
        "complexity": "the text repeats one kind of statement without building on it",
        "balance": "one statement carries most of the structure",
        "resilience": "removing the key statement would collapse the argument",
    }[weakest]
    return Y3Metrics(
        cohesion=round(cohesion, 3), complexity=round(complexity, 3), balance=round(balance, 3),
        resilience=round(resilience, 3), overall_quality=round(q, 3), rating=rating,
        interpretation=f"{rating.capitalize()} structure. Weakest axis: {weakest}; {advice}.",
    )
