"""Domain model for the NEBRASKA 1.0 Narrative Engineering Stack.

Layer 1  Parameter   — the single non-negotiable rule that closes the system.
Layer 2  Logic       — the components deduced from the Parameter.
Layer 3  Expression  — the final render of the logical schematic.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, Field


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


class Layer(str, Enum):
    parameter = "parameter"
    logic = "logic"
    expression = "expression"


class Substrate(str, Enum):
    """The substrate the engine is applied to (the protocol is substrate-agnostic)."""

    fiction = "fiction"
    brand_strategy = "brand_strategy"
    training = "training"
    alignment = "alignment"
    leadership = "leadership"


class BuildMode(str, Enum):
    standard = "standard"            # Parameter first, characters deduced
    gravity_first = "gravity_first"  # Advanced: a character IS the axiom


class FirstComponentType(str, Enum):
    trope = "trope"
    literal_object = "literal_object"
    emotional_state = "emotional_state"
    character = "character"  # gravity-first mode only


class ComponentRole(str, Enum):
    killing_mechanism = "killing_mechanism"
    corpse = "corpse"
    resistor = "resistor"
    reactor = "reactor"
    inciter = "inciter"
    misleading_clue = "misleading_clue"
    wounded_bear = "wounded_bear"


class ComponentStatus(str, Enum):
    proposed = "proposed"
    accepted = "accepted"
    rejected = "rejected"
    stale = "stale"  # the Parameter changed after this component was deduced


class ExpressionFormat(str, Enum):
    story_outline = "story_outline"
    brand_narrative = "brand_narrative"
    training_module = "training_module"
    pitch = "pitch"
    alignment_brief = "alignment_brief"
    leadership_story = "leadership_story"


ROLE_DEFINITIONS: dict[ComponentRole, str] = {
    ComponentRole.killing_mechanism: (
        "The structural opposite of the Parameter whose sole function is to negate the rule. "
        "There is exactly one."
    ),
    ComponentRole.corpse: (
        "Narrative fuel, not people. Fails or dies in an escalating sequence that proves the "
        "Killing Mechanism is lethal and teaches the central component how to satisfy the rule."
    ),
    ComponentRole.resistor: (
        "Pushes back against the Parameter so it must earn its victory: institutions, norms, "
        "internal doubts."
    ),
    ComponentRole.reactor: (
        "Changes shape under pressure, revealing the Parameter's true impact on people, teams "
        "or systems."
    ),
    ComponentRole.inciter: "The inciting event that applies pressure to the system.",
    ComponentRole.misleading_clue: (
        "Training device: presents a problem that hides the real issue, forcing diagnosis."
    ),
    ComponentRole.wounded_bear: (
        "Training device: reacts from pain or fear, forcing empathy-led de-escalation."
    ),
}

# Logic roles that must be accepted before Expression may be rendered.
REQUIRED_ROLES: dict[Substrate, list[ComponentRole]] = {
    Substrate.fiction: [
        ComponentRole.killing_mechanism,
        ComponentRole.corpse,
        ComponentRole.resistor,
        ComponentRole.reactor,
    ],
    Substrate.brand_strategy: [ComponentRole.killing_mechanism, ComponentRole.corpse],
    Substrate.training: [ComponentRole.killing_mechanism],
    Substrate.alignment: [
        ComponentRole.killing_mechanism,
        ComponentRole.inciter,
        ComponentRole.resistor,
    ],
    Substrate.leadership: [
        ComponentRole.killing_mechanism,
        ComponentRole.resistor,
        ComponentRole.reactor,
    ],
}

DEFAULT_FORMAT: dict[Substrate, ExpressionFormat] = {
    Substrate.fiction: ExpressionFormat.story_outline,
    Substrate.brand_strategy: ExpressionFormat.brand_narrative,
    Substrate.training: ExpressionFormat.training_module,
    Substrate.alignment: ExpressionFormat.alignment_brief,
    Substrate.leadership: ExpressionFormat.leadership_story,
}


# ─── Entities ─────────────────────────────────────────────────────────────────


class Parameter(BaseModel):
    first_component_type: FirstComponentType
    first_component: str = Field(..., description="The concrete first part, e.g. 'Final Girl'.")
    rule: str = Field(..., description="The single unbreakable rule, e.g. 'Vigilance must survive'.")
    rationale: str = ""
    locked_at: datetime = Field(default_factory=utcnow)


class Component(BaseModel):
    id: str = Field(default_factory=lambda: new_id("cmp"))
    role: ComponentRole
    name: str
    function: str = Field(..., description="What this part does for (or against) the Parameter.")
    rule: str | None = Field(None, description="Killing Mechanism only: its negating rule.")
    order: int | None = Field(None, description="Corpses only: escalation position, 1 = first.")
    status: ComponentStatus = ComponentStatus.proposed
    contributed_by: str = "user"
    created_at: datetime = Field(default_factory=utcnow)


class Expression(BaseModel):
    id: str = Field(default_factory=lambda: new_id("exp"))
    format: ExpressionFormat
    title: str
    content: str
    instructions: str = ""
    generated_by: str
    coherence_score: int
    parameter_rule: str
    stale: bool = False
    created_at: datetime = Field(default_factory=utcnow)


class TranscriptEntry(BaseModel):
    """One line of a build's append-only transcript.

    Organised sentience: the transcript, not the model's built-in memory, is the
    primary anchor for every AI call on the build. It is never edited or pruned.
    """

    seq: int
    at: datetime = Field(default_factory=utcnow)
    actor: str
    kind: str
    text: str


class Build(BaseModel):
    id: str = Field(default_factory=lambda: new_id("bld"))
    owner: str
    title: str
    substrate: Substrate
    mode: BuildMode = BuildMode.standard
    brief: str = ""
    parameter: Parameter | None = None
    components: list[Component] = Field(default_factory=list)
    expressions: list[Expression] = Field(default_factory=list)
    transcript: list[TranscriptEntry] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    def record(self, actor: str, kind: str, text: str) -> TranscriptEntry:
        entry = TranscriptEntry(seq=len(self.transcript) + 1, actor=actor, kind=kind, text=text)
        self.transcript.append(entry)
        return entry

    def active_components(self) -> list[Component]:
        return [c for c in self.components if c.status == ComponentStatus.accepted]

    def component(self, component_id: str) -> Component | None:
        return next((c for c in self.components if c.id == component_id), None)
