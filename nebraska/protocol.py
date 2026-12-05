"""The deterministic NEBRASKA 1.0 protocol engine.

Enforces the anti-entropic order of operations (Parameter -> Logic -> Expression)
and scores a build's coherence without any AI involvement. The AI layer proposes;
this module decides what is allowed.
"""

from __future__ import annotations

import re
from enum import Enum

from pydantic import BaseModel

from .domain import (
    REQUIRED_ROLES,
    Build,
    BuildMode,
    Component,
    ComponentRole,
    ComponentStatus,
    FirstComponentType,
    Layer,
    Parameter,
)


class ProtocolViolation(Exception):
    """Raised when a request would break the order of operations."""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


class Stage(str, Enum):
    awaiting_parameter = "awaiting_parameter"
    deducing_logic = "deducing_logic"
    ready_to_render = "ready_to_render"
    rendered = "rendered"


class Severity(str, Enum):
    error = "error"
    warning = "warning"
    info = "info"


class Finding(BaseModel):
    code: str
    severity: Severity
    layer: Layer
    message: str
    component_id: str | None = None


class CoherenceReport(BaseModel):
    score: int
    verdict: str  # load_bearing | unstable | entropic
    stage: Stage
    missing_roles: list[ComponentRole]
    findings: list[Finding]


MODAL_RE = re.compile(r"\b(must|cannot|can't|can ?not|will|shall|never|always|only)\b", re.I)
VIBE_WORDS = {
    "authentic", "disruptive", "innovative", "synergy", "synergistic", "bold", "dynamic",
    "passionate", "cutting-edge", "world-class", "next-gen", "game-changing", "vibrant",
    "inspiring", "empowering", "seamless", "holistic", "agile", "modern", "fresh", "edgy",
}
WEIGHTS = {Severity.error: 20, Severity.warning: 7, Severity.info: 0}


# ─── Stage & guards ───────────────────────────────────────────────────────────


def missing_roles(build: Build) -> list[ComponentRole]:
    present = {c.role for c in build.active_components()}
    return [r for r in REQUIRED_ROLES[build.substrate] if r not in present]


def stage(build: Build) -> Stage:
    if build.parameter is None:
        return Stage.awaiting_parameter
    if missing_roles(build):
        return Stage.deducing_logic
    if any(not e.stale for e in build.expressions):
        return Stage.rendered
    return Stage.ready_to_render


def require_parameter(build: Build) -> Parameter:
    if build.parameter is None:
        raise ProtocolViolation(
            "SYSTEM_INVERSION",
            "Layer 2 (Logic) cannot be built before Layer 1 (Parameter) is locked. "
            "Lock a single unbreakable rule first.",
            {"next_step": f"PUT /v1/builds/{build.id}/parameter"},
        )
    return build.parameter


def require_logic_complete(build: Build) -> None:
    require_parameter(build)
    missing = missing_roles(build)
    if missing:
        raise ProtocolViolation(
            "SYSTEM_INVERSION",
            "Layer 3 (Expression) cannot be rendered until the logical schematic is complete.",
            {
                "missing_roles": [r.value for r in missing],
                "next_step": f"POST /v1/builds/{build.id}/logic/deduce",
            },
        )


def validate_parameter_input(build: Build, param: Parameter) -> None:
    is_character = param.first_component_type == FirstComponentType.character
    if is_character and build.mode != BuildMode.gravity_first:
        raise ProtocolViolation(
            "CHARACTER_REQUIRES_GRAVITY_FIRST",
            "Starting from a character is the advanced protocol. Create the build with "
            "mode='gravity_first' and state the character's non-negotiable terminal as the rule.",
        )
    if not param.rule.strip():
        raise ProtocolViolation("PARAMETER_EMPTY", "The Parameter rule cannot be empty.")


def lock_parameter(build: Build, param: Parameter, force: bool = False) -> int:
    """Lock (or replace) the Parameter. Returns the number of components marked stale."""
    validate_parameter_input(build, param)
    if build.parameter is not None and not force:
        raise ProtocolViolation(
            "PARAMETER_LOCKED",
            "The Parameter is already locked. Changing it invalidates every deduction made "
            "from it; resend with force=true to proceed.",
            {"current_rule": build.parameter.rule},
        )
    staled = 0
    if build.parameter is not None and build.parameter.rule != param.rule:
        for c in build.components:
            if c.status in (ComponentStatus.accepted, ComponentStatus.proposed):
                c.status = ComponentStatus.stale
                staled += 1
        for e in build.expressions:
            e.stale = True
    build.parameter = param
    return staled


def validate_component(build: Build, comp: Component, replacing: str | None = None) -> None:
    require_parameter(build)
    if comp.role == ComponentRole.killing_mechanism and comp.status == ComponentStatus.accepted:
        existing = [
            c for c in build.active_components()
            if c.role == ComponentRole.killing_mechanism and c.id != replacing
        ]
        if existing:
            raise ProtocolViolation(
                "DUPLICATE_KILLING_MECHANISM",
                "A system has exactly one Killing Mechanism. Reject the current one first.",
                {"existing_id": existing[0].id},
            )


# ─── Coherence validation ─────────────────────────────────────────────────────


def _check_rule(text: str, layer: Layer, label: str, cid: str | None = None) -> list[Finding]:
    out: list[Finding] = []
    words = re.findall(r"[a-z][a-z\-']*", text.lower())
    if not MODAL_RE.search(text):
        out.append(Finding(
            code="RULE_NOT_LAW", severity=Severity.error, layer=layer, component_id=cid,
            message=f"{label} '{text}' is not phrased as a law. Use a modal: 'X must Y'.",
        ))
    vibes = sorted(VIBE_WORDS.intersection(words))
    if vibes:
        out.append(Finding(
            code="VIBES_DETECTED", severity=Severity.warning, layer=layer, component_id=cid,
            message=f"{label} leans on adjectives ({', '.join(vibes)}). Adjectives are "
                    "Layer 3 expression; a rule needs a subject and a non-negotiable verb.",
        ))
    sentences = [s for s in re.split(r"[.;!?]\s+", text.strip()) if s]
    if len(sentences) > 1 or len(MODAL_RE.findall(text)) > 1:
        out.append(Finding(
            code="COMPOUND_RULE", severity=Severity.error, layer=layer, component_id=cid,
            message=f"{label} contains more than one rule. Lock in exactly one.",
        ))
    if len(words) > 18:
        out.append(Finding(
            code="RULE_TOO_LONG", severity=Severity.warning, layer=layer, component_id=cid,
            message=f"{label} is {len(words)} words. An unbreakable rule fits in one breath.",
        ))
    return out


def evaluate(build: Build) -> CoherenceReport:
    findings: list[Finding] = []
    missing = missing_roles(build)

    if build.parameter is None:
        findings.append(Finding(
            code="NO_PARAMETER", severity=Severity.error, layer=Layer.parameter,
            message="No Parameter locked. The system is open; nothing can be deduced.",
        ))
    else:
        findings += _check_rule(build.parameter.rule, Layer.parameter, "Parameter")

    active = build.active_components()
    for role in missing:
        findings.append(Finding(
            code="MISSING_ROLE", severity=Severity.error, layer=Layer.logic,
            message=f"The schematic for '{build.substrate.value}' requires an accepted "
                    f"{role.value}.",
        ))

    for c in active:
        if len(c.function.split()) < 4:
            findings.append(Finding(
                code="COMPONENT_WITHOUT_FUNCTION", severity=Severity.warning,
                layer=Layer.logic, component_id=c.id,
                message=f"'{c.name}' has no stated function. Every part must earn its place.",
            ))
        if c.role == ComponentRole.killing_mechanism:
            if not c.rule:
                findings.append(Finding(
                    code="KILLING_MECHANISM_WITHOUT_RULE", severity=Severity.error,
                    layer=Layer.logic, component_id=c.id,
                    message="The Killing Mechanism needs its own negating rule, e.g. "
                            "'Complacency must destroy'.",
                ))
            else:
                findings += _check_rule(c.rule, Layer.logic, "Killing Mechanism rule", c.id)
                if build.parameter and c.rule.strip().lower() == build.parameter.rule.strip().lower():
                    findings.append(Finding(
                        code="NO_COLLISION", severity=Severity.error, layer=Layer.logic,
                        component_id=c.id,
                        message="The Killing Mechanism restates the Parameter instead of "
                                "negating it. There is no collision, so there is no engine.",
                    ))

    corpses = [c for c in active if c.role == ComponentRole.corpse]
    orders = [c.order for c in corpses]
    if corpses and (None in orders or len(set(orders)) != len(orders)):
        findings.append(Finding(
            code="CORPSE_SEQUENCE_UNDEFINED", severity=Severity.warning, layer=Layer.logic,
            message="Corpse Components must fail in a specific escalating sequence. Give each "
                    "a unique 'order'.",
        ))

    stale = [c for c in build.components if c.status == ComponentStatus.stale]
    if stale:
        findings.append(Finding(
            code="STALE_COMPONENTS", severity=Severity.info, layer=Layer.logic,
            message=f"{len(stale)} component(s) were deduced from a previous Parameter and "
                    "no longer count. Re-deduce or re-accept them.",
        ))
    if not active and build.parameter is not None:
        findings.append(Finding(
            code="NO_LOGIC", severity=Severity.info, layer=Layer.logic,
            message="Parameter locked. Next, deduce the Killing Mechanism.",
        ))

    score = max(0, 100 - sum(WEIGHTS[f.severity] for f in findings))
    verdict = "load_bearing" if score >= 80 else "unstable" if score >= 50 else "entropic"
    return CoherenceReport(
        score=score, verdict=verdict, stage=stage(build), missing_roles=missing,
        findings=findings,
    )
