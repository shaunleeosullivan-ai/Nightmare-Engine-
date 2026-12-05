"""AI assistance for each layer of the stack.

Two engines share one interface:
- ClaudeAssistant: Claude via the Anthropic SDK, using structured outputs so every
  response is schema-validated before it reaches the protocol engine.
- OfflineAssistant: deterministic heuristics, so the API is usable (and testable)
  with no model access.

Neither engine writes to a build. They return proposals; the protocol engine and
the user decide what is accepted.
"""

from __future__ import annotations

import re
from typing import Literal, Protocol

from pydantic import BaseModel, Field, ValidationError

from .domain import (
    REQUIRED_ROLES,
    Build,
    ComponentRole,
    ExpressionFormat,
    FirstComponentType,
    Layer,
    Substrate,
)
from .handshake import (
    OFFLINE_DRAFT,
    Audit,
    Draft,
    HandshakeSpec,
    PhysicistVerdict,
    offline_handshake,
    offline_physicist,
)
from .prompts import DOCTRINE, HANDSHAKE_DOCTRINE, audit_context, build_context
from .protocol import evaluate

# ─── Structured output schemas ────────────────────────────────────────────────


class ParameterCandidate(BaseModel):
    first_component_type: FirstComponentType
    first_component: str
    rule: str = Field(description="One sentence: subject + non-negotiable modal verb.")
    rationale: str = Field(description="What this rule closes off and what it forces next.")


class ParameterCandidates(BaseModel):
    candidates: list[ParameterCandidate]


class ComponentProposal(BaseModel):
    role: ComponentRole
    name: str
    function: str
    rule: str | None = Field(None, description="Killing Mechanism only.")
    order: int | None = Field(None, description="Corpse only: escalation position from 1.")


class LogicProposals(BaseModel):
    reasoning: str = Field(description="Two or three sentences on the collision driving these parts.")
    components: list[ComponentProposal]


class ExpressionDraft(BaseModel):
    title: str
    content: str = Field(description="The rendered expression, in Markdown.")


class AuditFinding(BaseModel):
    severity: Literal["error", "warning", "info"]
    layer: Layer
    component_id: str | None = None
    message: str
    suggestion: str


class AuditResult(BaseModel):
    summary: str
    inversion_detected: bool = Field(description="True if Layer 3 thinking leaked into Layers 1-2.")
    findings: list[AuditFinding]


# ─── Errors ───────────────────────────────────────────────────────────────────


class AIError(Exception):
    code = "AI_ERROR"
    status = 502


class AIRefusal(AIError):
    code = "AI_REFUSED"
    status = 422


class AIRateLimited(AIError):
    code = "AI_RATE_LIMITED"
    status = 429


class AIUnavailable(AIError):
    code = "AI_UNAVAILABLE"
    status = 503


# ─── Interface ────────────────────────────────────────────────────────────────


class Assistant(Protocol):
    name: str

    async def suggest_parameters(
        self, build: Build, first_component_type: FirstComponentType | None,
        first_component: str | None, count: int,
    ) -> ParameterCandidates: ...

    async def distill(self, brainstorm: str, substrate: Substrate, count: int) -> ParameterCandidates: ...

    async def deduce_logic(self, build: Build, roles: list[ComponentRole]) -> LogicProposals: ...

    async def render(self, build: Build, fmt: ExpressionFormat, instructions: str) -> ExpressionDraft: ...

    async def audit(self, build: Build) -> AuditResult: ...

    async def handshake(self, audit: Audit) -> HandshakeSpec: ...

    async def child(self, audit: Audit) -> Draft: ...

    async def physicist(self, audit: Audit, draft: str) -> PhysicistVerdict: ...

    async def ungoverned(self, prompt: str) -> str: ...


# ─── Claude ───────────────────────────────────────────────────────────────────


class ClaudeAssistant:
    def __init__(self, model: str, effort: str, client=None):
        import anthropic

        self._anthropic = anthropic
        self.client = client or anthropic.AsyncAnthropic()
        self.model = model
        self.effort = effort
        self.name = f"claude:{model}"

    async def _call(self, task: str, schema: type[BaseModel], context: str | None = None,
                    system: str = DOCTRINE):
        content = f"{context}\n\n{task}" if context else task
        a = self._anthropic
        try:
            response = await self.client.beta.messages.parse(
                model=self.model,
                max_tokens=16000,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": content}],
                output_config={"effort": self.effort},
                output_format=schema,
            )
        except a.RateLimitError as e:
            raise AIRateLimited("The model is rate limited. Retry shortly.") from e
        except a.AuthenticationError as e:
            raise AIUnavailable("Model credentials are missing or invalid.") from e
        except a.APIStatusError as e:
            raise AIError(f"Model API error ({e.status_code}).") from e
        except a.APIConnectionError as e:
            raise AIUnavailable("Could not reach the model API.") from e
        except ValidationError as e:
            raise AIError("The model returned output that did not match the schema.") from e

        if response.stop_reason == "refusal":
            raise AIRefusal("The model declined this request.")
        if response.stop_reason == "max_tokens":
            raise AIError("The model ran out of output tokens before finishing.")
        if response.parsed_output is None:
            raise AIError("The model returned output that did not match the schema.")
        return response.parsed_output

    async def ungoverned(self, prompt: str) -> str:
        """The A/B baseline: the bare prompt, no doctrine, no handshake."""
        a = self._anthropic
        try:
            response = await self.client.beta.messages.create(
                model=self.model, max_tokens=16000,
                betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                messages=[{"role": "user", "content": prompt}],
                output_config={"effort": self.effort},
            )
        except a.RateLimitError as e:
            raise AIRateLimited("The model is rate limited. Retry shortly.") from e
        except a.AuthenticationError as e:
            raise AIUnavailable("Model credentials are missing or invalid.") from e
        except a.APIStatusError as e:
            raise AIError(f"Model API error ({e.status_code}).") from e
        except a.APIConnectionError as e:
            raise AIUnavailable("Could not reach the model API.") from e
        if response.stop_reason == "refusal":
            raise AIRefusal("The model declined this request.")
        return "".join(b.text for b in response.content if b.type == "text")

    async def handshake(self, audit: Audit) -> HandshakeSpec:
        task = (
            "Run Phases 1-3 of the handshake on the prompt. Do not answer the prompt. "
            "List every independent demand it makes, and every binding constraint (axiom "
            "constraints first). σ must end in a yes/no test question."
        )
        if audit.source == "submitted":
            task += " A response has been submitted for audit; the handshake is still on the prompt."
        return await self._call(task, HandshakeSpec, audit_context(audit), HANDSHAKE_DOCTRINE)

    async def child(self, audit: Audit) -> Draft:
        task = (
            "You are the Child. Answer the prompt under the handshake in the transcript: satisfy F_n "
            "and every binding constraint, carry no ballast, and state your own limits briefly so the "
            "answer polices itself. If the transcript holds a Physicist verdict, fix every failure it "
            "names and obey its recycle constraint. Return only the answer as content."
        )
        return await self._call(task, Draft, audit_context(audit), HANDSHAKE_DOCTRINE)

    async def physicist(self, audit: Audit, draft: str) -> PhysicistVerdict:
        task = (
            "You are the Physicist. Test the response below against σ and run the Phase 5 Gravity "
            "Test. Quote the response as evidence for each check. If it floats, give the single "
            f"constraint the Child must ground in next.\n\n<response_under_audit>\n{draft}\n"
            "</response_under_audit>"
        )
        return await self._call(task, PhysicistVerdict, audit_context(audit), HANDSHAKE_DOCTRINE)

    async def suggest_parameters(self, build, first_component_type, first_component, count):
        constraint = ""
        if first_component_type:
            constraint += f" Every candidate must use first_component_type '{first_component_type.value}'."
        if first_component:
            constraint += f" Every candidate must start from the first component '{first_component}'."
        if build.mode.value == "gravity_first":
            constraint += " This is a gravity-first build: the character is the axiom."
        task = (
            f"Propose {count} distinct Parameter candidates for this build. Each must be a single "
            f"unbreakable rule suited to the '{build.substrate.value}' substrate and the brief."
            f"{constraint}"
        )
        return await self._call(task, ParameterCandidates, build_context(build))

    async def distill(self, brainstorm, substrate, count):
        task = (
            "A team has been brainstorming and produced the high-entropy material below: "
            "adjectives, vibes and half-ideas. Diagnose the system inversion and distill it into "
            f"{count} distinct Parameter candidates for the '{substrate.value}' substrate. Each "
            "rationale names which brainstorm fragments it absorbs and which it discards.\n\n"
            f"<brainstorm>\n{brainstorm}\n</brainstorm>"
        )
        return await self._call(task, ParameterCandidates)

    async def deduce_logic(self, build, roles):
        task = (
            "Deduce the Layer 2 components that the locked Parameter forces. Produce components "
            f"for these roles only: {', '.join(r.value for r in roles)}. Do not duplicate parts "
            "already accepted. Propose 2-4 Corpse Components when asked for corpses, and one of "
            "each other role unless the substrate clearly needs more."
        )
        return await self._call(task, LogicProposals, build_context(build))

    async def render(self, build, fmt, instructions):
        accepted_only = build.model_copy(update={"components": build.active_components()})
        task = (
            f"Render Layer 3 as a '{fmt.value}'. Use only the locked Parameter and the accepted "
            "components; every element of the render must trace back to one of them. "
            "Use Markdown."
        )
        if instructions:
            task += f"\n\n<render_instructions>\n{instructions}\n</render_instructions>"
        return await self._call(task, ExpressionDraft, build_context(accepted_only))

    async def audit(self, build):
        task = (
            "Audit this build for coherence. Check that the Killing Mechanism truly negates the "
            "Parameter, every component serves a function, corpses escalate, and that no Layer 3 "
            "vibes have leaked into Layers 1-2. Reference component ids. Be specific."
        )
        return await self._call(task, AuditResult, build_context(build))


# ─── Offline engine ───────────────────────────────────────────────────────────

_STOP = {
    "the", "a", "an", "and", "or", "of", "to", "for", "in", "on", "with", "our", "we", "is",
    "are", "be", "that", "this", "it", "as", "at", "by", "from", "about", "need", "needs",
    "want", "wants", "should", "story", "brand", "team", "company", "narrative", "build",
}
_ANTONYMS = {
    "vigilance": "Complacency", "trust": "Suspicion", "clarity": "Confusion",
    "truth": "Deception", "courage": "Fear", "focus": "Distraction", "hope": "Despair",
    "order": "Chaos", "safety": "Negligence", "security": "Complacency", "growth": "Stagnation",
    "connection": "Isolation", "quality": "Shortcuts", "speed": "Bureaucracy",
    "customer": "Indifference", "coordinator": "Overload", "memory": "Forgetting",
    "the final girl": "The Slasher", "final girl": "The Slasher", "love": "Indifference",
}
_VERB_INVERSE = {
    "survive": "destroy", "be filled": "stay empty", "remain empty": "be filled",
    "triumph": "fail", "be discovered": "stay buried", "win": "lose", "be heard": "be silenced",
    "hold": "break", "serve": "starve",
}
_VIBE_LAWS = {
    "disruptive": "The old way must break", "disrupt": "The old way must break",
    "authentic": "The truth must be shown, never claimed",
    "innovative": "The new must replace the old", "innovation": "The new must replace the old",
    "secure": "Vigilance must survive", "security": "Vigilance must survive",
    "trust": "Trust must be earned in public", "fast": "Speed must never cost quality",
    "simple": "Complexity must not reach the user", "human": "The person must matter more than the process",
    "bold": "The safe choice must lose",
}
_DEFAULT_TROPE = {
    Substrate.fiction: "Final Girl", Substrate.brand_strategy: "The Vigilant Guardian",
    Substrate.training: "The Difficult Customer", Substrate.alignment: "The Overwhelmed Coordinator",
    Substrate.leadership: "The Reluctant Leader",
}


def _keywords(text: str) -> list[str]:
    words = re.findall(r"[A-Za-z][A-Za-z\-']+", text)
    return [w for w in words if w.lower() not in _STOP and len(w) > 3]


def _split_rule(rule: str) -> tuple[str, str]:
    m = re.match(r"\s*(.+?)\s+(?:must|will|shall|cannot|can't)\s+(.+?)\.?\s*$", rule, re.I)
    return (m.group(1), m.group(2)) if m else (rule.strip().rstrip("."), "survive")


def _mid(text: str) -> str:
    """Lower-case a leading article so a phrase reads correctly mid-sentence."""
    return text[0].lower() + text[1:] if re.match(r"(The|A|An) ", text) else text


def _negate(rule: str) -> tuple[str, str]:
    """Return (killing mechanism name, its negating rule)."""
    subject, verb = _split_rule(rule)
    opposite = _ANTONYMS.get(subject.lower())
    if opposite:
        inverse = _VERB_INVERSE.get(verb.lower()) or _VERB_INVERSE.get(verb.split()[0].lower(), "destroy")
        return opposite, f"{opposite} must {inverse}"
    return f"The force that breaks {_mid(subject)}", f"{subject} must not {verb}"


class OfflineAssistant:
    name = "offline"

    async def handshake(self, audit):
        return offline_handshake(audit)

    async def child(self, audit):
        return Draft(content=OFFLINE_DRAFT)

    async def physicist(self, audit, draft):
        return offline_physicist(audit, draft)

    async def ungoverned(self, prompt):
        return OFFLINE_DRAFT

    async def suggest_parameters(self, build, first_component_type, first_component, count):
        kws = _keywords(f"{build.title} {build.brief}")
        concept = (kws[0] if kws else "The core").capitalize()
        trope = first_component or _DEFAULT_TROPE[build.substrate]
        pool = [
            ParameterCandidate(
                first_component_type=FirstComponentType.trope, first_component=trope,
                rule=f"{concept} must survive",
                rationale=f"'{trope}' installs a survival law; everything else must try to kill {concept}.",
            ),
            ParameterCandidate(
                first_component_type=FirstComponentType.literal_object,
                first_component=first_component or f"The {concept.lower()} gap",
                rule=f"The {concept.lower()} gap must be filled",
                rationale="A hole to be filled generates a quest with a clear finish line.",
            ),
            ParameterCandidate(
                first_component_type=FirstComponentType.emotional_state,
                first_component=first_component or "Urgency",
                rule=f"Every element must serve {(first_component or 'urgency').lower()}",
                rationale="An emotional law forces setting, tone and threat to stay congruent.",
            ),
        ]
        if build.mode.value == "gravity_first":
            name = first_component or concept
            pool.insert(0, ParameterCandidate(
                first_component_type=FirstComponentType.character, first_component=name,
                rule=f"{name} must triumph",
                rationale="The character is a fixed mass; the plot is deduced around this terminal.",
            ))
        if first_component_type:
            pool = [c for c in pool if c.first_component_type == first_component_type] or pool
        return ParameterCandidates(candidates=pool[:count])

    async def distill(self, brainstorm, substrate, count):
        seen, out = set(), []
        for word in re.findall(r"[a-z]+", brainstorm.lower()):
            law = _VIBE_LAWS.get(word)
            if law and law not in seen:
                seen.add(law)
                out.append(ParameterCandidate(
                    first_component_type=FirstComponentType.trope,
                    first_component=_DEFAULT_TROPE[substrate], rule=law,
                    rationale=f"Converts the adjective '{word}' into a law about what must happen.",
                ))
        for kw in _keywords(brainstorm):
            if len(out) >= count:
                break
            law = f"{kw.capitalize()} must survive"
            if law not in seen:
                seen.add(law)
                out.append(ParameterCandidate(
                    first_component_type=FirstComponentType.trope,
                    first_component=_DEFAULT_TROPE[substrate], rule=law,
                    rationale=f"Treats '{kw}' as the component the system exists to protect.",
                ))
        return ParameterCandidates(candidates=out[:count])

    async def deduce_logic(self, build, roles):
        assert build.parameter is not None
        rule = build.parameter.rule
        subject, _ = _split_rule(rule)
        opposite, km_rule = _negate(rule)
        out: list[ComponentProposal] = []
        for role in roles:
            if role == ComponentRole.killing_mechanism:
                out.append(ComponentProposal(
                    role=role, name=opposite, rule=km_rule,
                    function=f"Exists solely to negate '{rule}'; its collision with {_mid(subject)} is the engine.",
                ))
            elif role == ComponentRole.corpse:
                for i, stage_name in enumerate(["warning", "near-miss", "catastrophe"], start=1):
                    out.append(ComponentProposal(
                        role=role, order=i, name=f"The {stage_name}",
                        function=f"Falls to {_mid(opposite)} at {stage_name} scale, proving it is lethal and "
                                 f"teaching {_mid(subject)} what surviving requires.",
                    ))
            elif role == ComponentRole.resistor:
                out.append(ComponentProposal(
                    role=role, name="Institutional inertia",
                    function=f"Pushes back on {_mid(subject)} so the rule has to be earned, not granted.",
                ))
            elif role == ComponentRole.reactor:
                out.append(ComponentProposal(
                    role=role, name="The bystander who changes",
                    function=f"Transforms under pressure, revealing what '{rule}' costs and gives.",
                ))
            elif role == ComponentRole.inciter:
                out.append(ComponentProposal(
                    role=role, name="The Friday Afternoon Disaster",
                    function=f"The event that forces {_mid(opposite)} and {_mid(subject)} into contact.",
                ))
            elif role == ComponentRole.misleading_clue:
                out.append(ComponentProposal(
                    role=role, name="The surface complaint",
                    function="Presents a visible problem that hides the real issue; trains diagnosis.",
                ))
            elif role == ComponentRole.wounded_bear:
                out.append(ComponentProposal(
                    role=role, name="The frightened escalator",
                    function="Reacts from pain or fear; trains empathy-led de-escalation.",
                ))
        return LogicProposals(
            reasoning=f"'{rule}' collides with '{km_rule}'. Every other part is forced by that collision.",
            components=out,
        )

    async def render(self, build, fmt, instructions):
        assert build.parameter is not None
        p = build.parameter
        active = build.active_components()
        lines = [f"# {build.title}", "", f"**Parameter:** {p.rule}  ", f"*First component: {p.first_component}*", ""]
        for role in ComponentRole:
            parts = sorted((c for c in active if c.role == role), key=lambda c: c.order or 0)
            if not parts:
                continue
            lines.append(f"## {role.value.replace('_', ' ').title()}")
            for c in parts:
                prefix = f"{c.order}. " if c.order else "- "
                rule = f" (*{c.rule}*)" if c.rule else ""
                lines.append(f"{prefix}**{c.name}**{rule}: {c.function}")
            lines.append("")
        if instructions:
            lines += ["## Render notes", instructions, ""]
        lines.append(
            "*Offline render: a schematic, not prose. Configure an AI provider for full Layer 3 output.*"
        )
        return ExpressionDraft(title=f"{build.title}: {fmt.value.replace('_', ' ')}", content="\n".join(lines))

    async def audit(self, build):
        report = evaluate(build)
        return AuditResult(
            summary=f"Deterministic audit: score {report.score} ({report.verdict}).",
            inversion_detected=any(f.code == "VIBES_DETECTED" for f in report.findings),
            findings=[
                AuditFinding(
                    severity=f.severity.value, layer=f.layer, component_id=f.component_id,
                    message=f.message, suggestion="See the protocol rule named in the finding code.",
                )
                for f in report.findings
            ],
        )


def roles_to_deduce(build: Build, requested: list[ComponentRole] | None) -> list[ComponentRole]:
    if requested:
        return requested
    present = {c.role for c in build.active_components()}
    return [r for r in REQUIRED_ROLES[build.substrate] if r not in present]
