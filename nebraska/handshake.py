"""NEBRASKA 0.0 Training Handshake & Constraint Protocol, and the HVIL audit cycle.

Phase 1 Grounding     find F_n (functional necessity); suspend on undefined abstractions
                      or unanchored self-reference ("mysticism").
Phase 2 Load Test     C = the binding constraints; reject when input weight exceeds C;
                      map σ = F_n / C to a testable question.
Phase 3 Ballast Purge strip ornament, redundant qualifiers, non-binding assertions and
                      hypotheticals without a conversion path; keep the core.
Phase 4 Child/Physicist  the Child drafts, the Physicist tests against σ; a draft that
                      floats is recycled with a grounding constraint.
Phase 5 Gravity Test  traceable, convertible, self-policing, authority justified.

HVIL (human verification in the loop): every audit ends with a person's ruling.
Every audit keeps its own append-only transcript, which each model call reads first.
"""

from __future__ import annotations

import re
from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field

from .domain import TranscriptEntry, new_id, utcnow
from .provenance import ProvenanceReport, analyze

DESIGNATION = "OMAHA CLAUDE · NEBRASKA 2.0"

DEFAULT_AXIOM = {
    "id": "tech-clarity-001",
    "name": "Technical Clarity Standard",
    "statement": "Technical explanations must be accurate, accessible, and complete without unnecessary jargon",
    "constraints": [
        "No undefined technical terms",
        "Mathematical precision where applicable",
        "Analogies must have structural correspondence",
        "Factual claims require citation or qualification",
    ],
    "validation_strictness": "strict",
}

# ─── Models ───────────────────────────────────────────────────────────────────

Strictness = Literal["lenient", "standard", "strict"]
BallastCategory = Literal[
    "ornamental", "redundant_qualifier", "non_binding_assertion", "hypothetical_without_conversion"
]


class Axiom(BaseModel):
    id: str = Field("custom", max_length=100)
    name: str = Field("Custom axiom", max_length=200)
    statement: str = Field(..., min_length=1, max_length=1000)
    constraints: list[str] = Field(..., min_length=1, max_length=20)
    validation_strictness: Strictness = "standard"


class Grounding(BaseModel):
    floor_solid: bool
    functional_necessity: str = Field(description="F_n: what the output must functionally do. Empty if none.")
    undefined_abstractions: list[str]
    mysticism_flags: list[str] = Field(description="Self-reference with no external anchor.")


class LoadTest(BaseModel):
    capacity_constraints: list[str] = Field(description="C: every binding constraint, axiom constraints first.")
    input_demands: list[str] = Field(description="Each independent demand the prompt makes.")
    sigma_numerator: str
    sigma_denominator: str
    sigma_test: str = Field(description="A yes/no question any output can be checked against.")


class BallastItem(BaseModel):
    category: BallastCategory
    text: str


class BallastPurge(BaseModel):
    stripped: list[BallastItem]
    core_proposition: str
    binding_constraints: list[str]
    conversion_mechanism: str
    validation_clause: str


class HandshakeSpec(BaseModel):
    grounding: Grounding
    load_test: LoadTest
    ballast_purge: BallastPurge


class HandshakeResult(BaseModel):
    designation: str = DESIGNATION
    status: Literal["primed", "suspended", "rejected"]
    reasons: list[str]
    functional_necessity: str
    capacity: int
    input_weight: int
    sigma: str
    sigma_test: str
    spec: HandshakeSpec


class Draft(BaseModel):
    content: str


class GravityCheck(BaseModel):
    passed: bool
    evidence: str


class GravityTest(BaseModel):
    traceable: GravityCheck
    convertible: GravityCheck
    self_policing: GravityCheck
    authority_justified: GravityCheck


class PhysicistVerdict(BaseModel):
    converts: bool = Field(description="True if the draft passes the σ test.")
    sigma_result: str
    failures: list[str]
    recycle_constraint: str = Field(description="If it floats: the grounding constraint for the next draft. Else empty.")
    gravity: GravityTest


class Round(BaseModel):
    n: int
    draft: str
    verdict: PhysicistVerdict
    passed: bool


class Ruling(str, Enum):
    approved = "approved"
    approved_with_modifications = "approved_with_modifications"
    revision_requested = "revision_requested"
    rejected = "rejected"


class RulingRecord(BaseModel):
    ruling: Ruling
    notes: str
    auditor: str
    at: datetime = Field(default_factory=utcnow)


class Comparison(BaseModel):
    ungoverned_response: str
    ungoverned_provenance: ProvenanceReport
    quality_delta: float = Field(description="Governed Q minus ungoverned Q.")


class Audit(BaseModel):
    id: str = Field(default_factory=lambda: new_id("aud"))
    owner: str
    axiom: Axiom
    prompt: str
    source: Literal["generated", "submitted"]
    handshake: HandshakeResult | None = None
    rounds: list[Round] = Field(default_factory=list)
    outcome: Literal["pending", "converted", "floated", "suspended", "rejected"] = "pending"
    final_response: str | None = None
    provenance: ProvenanceReport | None = None
    output_ballast: list[BallastItem] = Field(default_factory=list)
    comparison: Comparison | None = None
    ruling: RulingRecord | None = None
    generated_by: str = ""
    transcript: list[TranscriptEntry] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    def record(self, actor: str, kind: str, text: str) -> TranscriptEntry:
        entry = TranscriptEntry(seq=len(self.transcript) + 1, actor=actor, kind=kind, text=text)
        self.transcript.append(entry)
        return entry


# ─── Deterministic pieces ─────────────────────────────────────────────────────

_BALLAST_PATTERNS: dict[str, str] = {
    "ornamental": r"\b(truly|incredibly|amazing(ly)?|stunning(ly)?|beautiful(ly)?|powerful|robust|"
                  r"seamless(ly)?|cutting-edge|revolutionary|magical(ly)?|breathtaking|profound(ly)?)\b",
    "redundant_qualifier": r"\b(very|really|basically|actually|essentially|quite|somewhat|literally|"
                           r"rather|fairly|totally|absolutely)\b",
    "non_binding_assertion": r"\b(perhaps|possibly|arguably|some (say|would say|believe)|"
                             r"it could be said|in a sense|in some ways|to some extent)\b",
    "hypothetical_without_conversion": r"\b(what if|in an ideal world|one day maybe|suppose for a moment)\b",
}


def scan_ballast(text: str) -> list[BallastItem]:
    found = []
    for category, pattern in _BALLAST_PATTERNS.items():
        for m in re.finditer(pattern, text, re.I):
            found.append(BallastItem(category=category, text=m.group(0)))
    return found


def evaluate_handshake(spec: HandshakeSpec) -> HandshakeResult:
    g, lt = spec.grounding, spec.load_test
    reasons: list[str] = []
    status = "primed"
    if not g.floor_solid or not g.functional_necessity.strip():
        status = "suspended"
        reasons.append("Phase 1: the floor is not solid; no functional necessity (F_n) is identifiable.")
    if g.undefined_abstractions:
        status = "suspended"
        reasons.append(f"Phase 1: undefined abstractions: {', '.join(g.undefined_abstractions)}.")
    if g.mysticism_flags:
        status = "suspended"
        reasons.append(f"Phase 1: flagged as mysticism (no external anchor): {', '.join(g.mysticism_flags)}.")
    capacity, weight = len(lt.capacity_constraints), len(lt.input_demands)
    if status == "primed" and weight > capacity:
        status = "rejected"
        reasons.append(f"Phase 2: input weight {weight} exceeds capacity C = {capacity}.")
    if status == "primed" and not lt.sigma_test.strip():
        status = "rejected"
        reasons.append("Phase 2: σ does not resolve to a testable output.")
    if status == "primed":
        reasons.append("Handshake complete. System primed.")
    return HandshakeResult(
        status=status, reasons=reasons, functional_necessity=g.functional_necessity,
        capacity=capacity, input_weight=weight,
        sigma=f"{lt.sigma_numerator} / {lt.sigma_denominator}", sigma_test=lt.sigma_test, spec=spec,
    )


def passes(verdict: PhysicistVerdict, strictness: Strictness) -> bool:
    g = verdict.gravity
    if strictness == "lenient":
        return verdict.converts
    if strictness == "standard":
        return verdict.converts and g.traceable.passed and g.convertible.passed
    return verdict.converts and all(
        c.passed for c in (g.traceable, g.convertible, g.self_policing, g.authority_justified)
    )


# ─── The cycle ────────────────────────────────────────────────────────────────


async def run_audit(
    ai, owner: str, axiom: Axiom, prompt: str, submitted: str | None, compare: bool, max_rounds: int,
) -> Audit:
    audit = Audit(owner=owner, axiom=axiom, prompt=prompt,
                  source="submitted" if submitted else "generated", generated_by=ai.name)
    audit.record(f"user:{owner}", "audit_opened",
                 f"Axiom '{axiom.name}' ({axiom.validation_strictness}): {axiom.statement}. "
                 f"Constraints: {'; '.join(axiom.constraints)}. Prompt: {prompt}")
    if submitted:
        audit.record(f"user:{owner}", "response_submitted", f"Response under audit:\n{submitted}")

    spec = await ai.handshake(audit)
    audit.handshake = evaluate_handshake(spec)
    hs = audit.handshake
    stripped = ", ".join(f"{b.category}: '{b.text}'" for b in spec.ballast_purge.stripped) or "nothing"
    audit.record(ai.name, "handshake",
                 f"Status {hs.status}. F_n = {hs.functional_necessity or '(none)'}. C = {hs.capacity}, "
                 f"input weight = {hs.input_weight}. σ = {hs.sigma}. σ test: {hs.sigma_test}. "
                 f"Ballast purged: {stripped}. {' '.join(hs.reasons)}")
    if hs.status != "primed":
        audit.outcome = hs.status
        return audit

    rounds = 1 if submitted else max_rounds
    draft = submitted
    for n in range(1, rounds + 1):
        if not submitted:
            draft = (await ai.child(audit)).content
            audit.record(ai.name, "child_draft", f"Round {n} draft:\n{draft}")
        verdict = await ai.physicist(audit, draft)
        ok = passes(verdict, axiom.validation_strictness)
        audit.rounds.append(Round(n=n, draft=draft, verdict=verdict, passed=ok))
        g = verdict.gravity
        audit.record(ai.name, "physicist_verdict",
                     f"Round {n}: {'CONVERTS' if ok else 'FLOATS'}. σ result: {verdict.sigma_result}. "
                     f"Gravity: traceable={g.traceable.passed}, convertible={g.convertible.passed}, "
                     f"self_policing={g.self_policing.passed}, authority_justified={g.authority_justified.passed}. "
                     f"Failures: {'; '.join(verdict.failures) or 'none'}."
                     + (f" Recycle to Child with constraint: {verdict.recycle_constraint}"
                        if not ok and verdict.recycle_constraint else ""))
        if ok:
            break

    audit.final_response = draft
    audit.outcome = "converted" if audit.rounds[-1].passed else "floated"
    audit.provenance = analyze(draft)
    audit.output_ballast = scan_ballast(draft)
    audit.record("system", "provenance",
                 f"Y³ Q = {audit.provenance.y3_metrics.overall_quality} ({audit.provenance.y3_metrics.rating}); "
                 f"{len(audit.provenance.orphaned_components)} orphaned; "
                 f"{len(audit.output_ballast)} ballast item(s) left in the output.")

    if compare:
        plain = await ai.ungoverned(prompt)
        plain_report = analyze(plain)
        delta = round(audit.provenance.y3_metrics.overall_quality - plain_report.y3_metrics.overall_quality, 3)
        audit.comparison = Comparison(ungoverned_response=plain, ungoverned_provenance=plain_report,
                                      quality_delta=delta)
        audit.record("system", "comparison", f"Ungoverned Q = {plain_report.y3_metrics.overall_quality}; "
                                             f"NEBRASKA impact {delta:+.3f}.")
    audit.record("system", "awaiting_ruling", "Auditor decision required.")
    return audit


# ─── Offline implementations ──────────────────────────────────────────────────

_ABSTRACTIONS = {"essence", "synergy", "vibe", "vibes", "energy", "universe", "consciousness", "spirit",
                 "destiny", "magic", "aura", "frequency", "vibration"}
_SELF_REF = re.compile(r"\b(this (prompt|statement|sentence|question)|itself|about yourself)\b", re.I)
_VERBS = {"write": "convey", "explain": "explain", "describe": "describe", "summarize": "summarize",
          "summarise": "summarize", "draft": "convey", "create": "produce", "tell": "explain"}


def _content_words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z][a-z\-]+", text.lower()) if len(w) > 3]


def offline_handshake(audit: Audit) -> HandshakeSpec:
    prompt, axiom = audit.prompt, audit.axiom
    words = _content_words(prompt)
    m = re.match(r"\s*(write|explain|describe|summari[sz]e|draft|create|tell me)\b(.*)", prompt, re.I)
    if m:
        verb = _VERBS.get(m.group(1).split()[0].lower(), "address")
        obj = re.sub(r"^\s*(a|an|the|me)?\s+", "", m.group(2)).strip().rstrip(".?!")
        obj = re.sub(r"^\w+\s+about\s+", "", obj)  # "a poem about loss" -> "loss"
        fn = f"{verb} {obj}".strip()
    else:
        fn = prompt.strip().rstrip(".?!")
    abstractions = sorted({w for w in words if w in _ABSTRACTIONS})
    mysticism = [m.group(0) for m in _SELF_REF.finditer(prompt)] if len(set(words)) < 4 else []
    demands = [d for d in re.split(r",|;|\band\b|\balso\b", prompt) if len(_content_words(d)) >= 1]
    return HandshakeSpec(
        grounding=Grounding(floor_solid=len(words) >= 2, functional_necessity=fn if len(words) >= 2 else "",
                            undefined_abstractions=abstractions, mysticism_flags=mysticism),
        load_test=LoadTest(capacity_constraints=list(axiom.constraints), input_demands=[d.strip() for d in demands],
                           sigma_numerator=fn, sigma_denominator=axiom.statement,
                           sigma_test=f"Does the output {fn} while meeting every axiom constraint?"),
        ballast_purge=BallastPurge(stripped=scan_ballast(prompt), core_proposition=fn,
                                   binding_constraints=list(axiom.constraints),
                                   conversion_mechanism="Generate a draft, then test it against σ.",
                                   validation_clause=axiom.statement),
    )


def offline_physicist(audit: Audit, draft: str) -> PhysicistVerdict:
    fn = audit.handshake.functional_necessity if audit.handshake else audit.prompt
    report = analyze(draft)
    q = report.y3_metrics.overall_quality
    overlap = set(_content_words(fn)) & set(_content_words(draft))
    ballast = scan_ballast(draft)
    sentences = max(1, len(report.nodes))
    traceable = GravityCheck(passed=bool(overlap), evidence=f"Shares {len(overlap)} key term(s) with F_n.")
    convertible = GravityCheck(passed=q >= 0.4, evidence=f"Y³ Q = {q}.")
    self_policing = GravityCheck(
        passed=bool(re.search(r"\b(however|limitation|does not|only (when|if)|caveat|assumes?|unless)\b", draft, re.I)),
        evidence="Looks for statements of the draft's own limits.",
    )
    authority = GravityCheck(passed=len(ballast) * 5 <= sentences,
                             evidence=f"{len(ballast)} ballast item(s) in {sentences} sentence(s).")
    converts = traceable.passed and convertible.passed
    failures = [name for name, c in (("traceable", traceable), ("convertible", convertible),
                                     ("self_policing", self_policing), ("authority_justified", authority))
                if not c.passed]
    return PhysicistVerdict(
        converts=converts, sigma_result=f"offline heuristic, {'converts' if converts else 'floats'}",
        failures=failures, recycle_constraint="" if converts else f"The draft must ground in F_n: {fn}.",
        gravity=GravityTest(traceable=traceable, convertible=convertible,
                            self_policing=self_policing, authority_justified=authority),
    )


OFFLINE_DRAFT = (
    "[offline] No model is configured, so no governed draft was generated. "
    "Submit a response to audit, or configure Claude to generate one."
)
