"""NEBRASKA 1.0 HTTP API.

Run:  uvicorn nebraska.api:app --reload
Docs: /docs (Swagger UI) and /openapi.json
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

from . import __version__
from .ai import (
    AIError,
    Assistant,
    AuditResult,
    ClaudeAssistant,
    LogicProposals,
    OfflineAssistant,
    ParameterCandidates,
    roles_to_deduce,
)
from .config import Settings, load_settings
from .domain import (
    DEFAULT_FORMAT,
    REQUIRED_ROLES,
    ROLE_DEFINITIONS,
    Build,
    BuildMode,
    Component,
    ComponentRole,
    ComponentStatus,
    Expression,
    ExpressionFormat,
    FirstComponentType,
    Parameter,
    Substrate,
    TranscriptEntry,
)
from .protocol import CoherenceReport, ProtocolViolation, evaluate, stage
from . import protocol
from .handshake import DEFAULT_AXIOM, Audit, Axiom, HandshakeResult, Ruling, RulingRecord, evaluate_handshake, run_audit
from .provenance import ProvenanceReport, analyze
from .store import Store

log = logging.getLogger("nebraska")


# ─── Request / response models ────────────────────────────────────────────────


class BuildCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    substrate: Substrate
    mode: BuildMode = BuildMode.standard
    brief: str = Field("", max_length=8000)


class BuildUpdate(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=200)
    brief: str | None = Field(None, max_length=8000)


class NoteCreate(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)
    author: str = Field("user", max_length=100)


class BuildView(Build):
    stage: protocol.Stage
    coherence_score: int


class SuggestParametersRequest(BaseModel):
    first_component_type: FirstComponentType | None = None
    first_component: str | None = Field(None, max_length=200)
    count: int = Field(3, ge=1, le=6)


class DistillRequest(BaseModel):
    brainstorm: str = Field(..., min_length=1, max_length=20000)
    substrate: Substrate = Substrate.brand_strategy
    count: int = Field(3, ge=1, le=6)


class LockParameterRequest(BaseModel):
    first_component_type: FirstComponentType
    first_component: str = Field(..., min_length=1, max_length=200)
    rule: str = Field(..., min_length=1, max_length=300)
    rationale: str = Field("", max_length=2000)
    force: bool = False


class LockParameterResponse(BaseModel):
    build: BuildView
    components_marked_stale: int


class DeduceRequest(BaseModel):
    roles: list[ComponentRole] | None = Field(
        None, description="Roles to deduce. Defaults to the roles the schematic is still missing."
    )


class DeduceResponse(BaseModel):
    reasoning: str
    proposed: list[Component]
    generated_by: str


class ComponentCreate(BaseModel):
    role: ComponentRole
    name: str = Field(..., min_length=1, max_length=200)
    function: str = Field(..., min_length=1, max_length=2000)
    rule: str | None = Field(None, max_length=300)
    order: int | None = Field(None, ge=1)
    contributed_by: str = Field("user", max_length=100)
    status: ComponentStatus = ComponentStatus.accepted


class ComponentPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    function: str | None = Field(None, min_length=1, max_length=2000)
    rule: str | None = Field(None, max_length=300)
    order: int | None = Field(None, ge=1)
    status: ComponentStatus | None = None


class RenderRequest(BaseModel):
    format: ExpressionFormat | None = Field(None, description="Defaults to the substrate's format.")
    instructions: str = Field("", max_length=4000, description="Audience, length, tone. Layer 3 only.")


class AnalyzeRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=100_000)


class HandshakeRequest(BaseModel):
    axiom: Axiom = Field(default_factory=lambda: Axiom(**DEFAULT_AXIOM))
    prompt: str = Field(..., min_length=1, max_length=20_000)


class AuditCreate(HandshakeRequest):
    response: str | None = Field(
        None, max_length=100_000,
        description="Audit this existing response instead of generating one (HVIL on any text).",
    )
    compare: bool = Field(False, description="Also generate an ungoverned answer and compare Y³ quality.")
    max_rounds: int = Field(2, ge=1, le=3, description="Child/Physicist recycle rounds.")


class RulingRequest(BaseModel):
    ruling: Ruling
    notes: str = Field("", max_length=4000)
    auditor: str = Field("auditor", max_length=100)


class AuditResponse(BaseModel):
    deterministic: CoherenceReport
    ai: AuditResult
    generated_by: str


# ─── App factory ──────────────────────────────────────────────────────────────


def _describe(c: Component) -> str:
    extra = f", rule '{c.rule}'" if c.rule else ""
    extra += f", order {c.order}" if c.order else ""
    return f"{c.role.value} '{c.name}' [{c.id}] ({c.status.value}{extra}): {c.function}"


def make_assistant(settings: Settings) -> Assistant:
    provider = settings.ai_provider
    if provider == "auto":
        has_creds = os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN")
        provider = "claude" if has_creds else "offline"
    if provider == "claude":
        return ClaudeAssistant(model=settings.model, effort=settings.effort)
    return OfflineAssistant()


def _err(status: int, code: str, message: str, details: dict | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "details": details or {}}},
    )


def create_app(settings: Settings | None = None, assistant: Assistant | None = None) -> FastAPI:
    settings = settings or load_settings()
    store = Store(settings.db_path)
    ai = assistant or make_assistant(settings)
    key_owners = {
        k: "key_" + hashlib.sha256(k.encode()).hexdigest()[:16] for k in settings.api_keys
    }

    app = FastAPI(
        title="NEBRASKA 1.0 — Narrative Engineering API",
        version=__version__,
        description=(
            "The operating system for corporate coherence. Lock one unbreakable rule "
            "(Parameter), deduce the machine it demands (Logic), then render it (Expression). "
            "The order of operations is enforced: building out of order returns 409 SYSTEM_INVERSION."
        ),
    )
    app.add_middleware(
        CORSMiddleware, allow_origins=list(settings.cors_origins),
        allow_methods=["*"], allow_headers=["*"],
    )
    app.state.settings, app.state.store, app.state.ai = settings, store, ai

    # ── errors ──
    @app.exception_handler(ProtocolViolation)
    async def _protocol(_: Request, e: ProtocolViolation):
        return _err(409, e.code, e.message, e.details)

    @app.exception_handler(AIError)
    async def _ai(_: Request, e: AIError):
        log.warning("AI error: %s", e, exc_info=e.__cause__)
        return _err(e.status, e.code, str(e))

    @app.exception_handler(HTTPException)
    async def _http(_: Request, e: HTTPException):
        if isinstance(e.detail, dict):
            return _err(e.status_code, e.detail.get("code", "ERROR"), e.detail.get("message", ""))
        return _err(e.status_code, "ERROR", str(e.detail))

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, e: RequestValidationError):
        return _err(422, "INVALID_REQUEST", "Request failed validation.", {"errors": e.errors()})

    # ── dependencies ──
    def owner(x_api_key: str | None = Header(None, alias="X-API-Key")) -> str:
        if not settings.auth_enabled:
            return "dev"
        if x_api_key:
            for key, who in key_owners.items():
                if hmac.compare_digest(key, x_api_key):
                    return who
        raise HTTPException(401, {"code": "UNAUTHORIZED", "message": "Missing or invalid X-API-Key."})

    def load(build_id: str, who: str = Depends(owner)) -> Build:
        build = store.builds.get(who, build_id)
        if build is None:
            raise HTTPException(404, {"code": "BUILD_NOT_FOUND", "message": f"No build '{build_id}'."})
        return build

    def view(build: Build) -> BuildView:
        return BuildView(
            **build.model_dump(), stage=stage(build), coherence_score=evaluate(build).score
        )

    # ── meta ──
    @app.get("/health", tags=["meta"])
    async def health():
        return {"status": "ok", "version": __version__, "ai": ai.name}

    @app.get("/v1/protocol", tags=["meta"])
    async def describe_protocol():
        """Machine-readable description of the protocol, for clients and agents."""
        return {
            "stack": [
                {"layer": 1, "name": "parameter", "function": "Define the non-negotiable rule of the system."},
                {"layer": 2, "name": "logic", "function": "Deduce the functional components required."},
                {"layer": 3, "name": "expression", "function": "Instantiate the logical schematic."},
            ],
            "first_component_types": [t.value for t in FirstComponentType],
            "roles": {r.value: d for r, d in ROLE_DEFINITIONS.items()},
            "substrates": {
                s.value: {
                    "required_roles": [r.value for r in REQUIRED_ROLES[s]],
                    "default_format": DEFAULT_FORMAT[s].value,
                }
                for s in Substrate
            },
            "expression_formats": [f.value for f in ExpressionFormat],
        }

    # ── stateless ──
    @app.post("/v1/distill", response_model=ParameterCandidates, tags=["assist"])
    async def distill(req: DistillRequest, _: str = Depends(owner)):
        """Turn conference-room brainstorm output (adjectives, vibes) into Parameter candidates."""
        return await ai.distill(req.brainstorm, req.substrate, req.count)

    # ── builds ──
    @app.post("/v1/builds", response_model=BuildView, status_code=201, tags=["builds"])
    async def create_build(req: BuildCreate, who: str = Depends(owner)):
        build = Build(owner=who, **req.model_dump())
        build.record(
            f"user:{who}", "build_created",
            f"Created '{build.title}' ({build.substrate.value}, {build.mode.value}). Brief: {build.brief or '(none)'}",
        )
        return view(store.builds.save(build))

    @app.get("/v1/builds", response_model=list[BuildView], tags=["builds"])
    async def list_builds(
        who: str = Depends(owner), limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)
    ):
        return [view(b) for b in store.builds.list(who, limit, offset)]

    @app.get("/v1/builds/{build_id}", response_model=BuildView, tags=["builds"])
    async def get_build(build: Build = Depends(load)):
        return view(build)

    @app.patch("/v1/builds/{build_id}", response_model=BuildView, tags=["builds"])
    async def update_build(req: BuildUpdate, build: Build = Depends(load), who: str = Depends(owner)):
        for k, v in req.model_dump(exclude_none=True).items():
            setattr(build, k, v)
            build.record(f"user:{who}", "build_updated", f"{k.capitalize()} set to: {v}")
        return view(store.builds.save(build))

    @app.delete("/v1/builds/{build_id}", status_code=204, tags=["builds"])
    async def delete_build(build: Build = Depends(load), who: str = Depends(owner)):
        store.builds.delete(who, build.id)

    # ── layer 1: parameter ──
    @app.post("/v1/builds/{build_id}/parameter/suggest", response_model=ParameterCandidates, tags=["layer 1: parameter"])
    async def suggest_parameter(req: SuggestParametersRequest, build: Build = Depends(load)):
        return await ai.suggest_parameters(build, req.first_component_type, req.first_component, req.count)

    @app.put("/v1/builds/{build_id}/parameter", response_model=LockParameterResponse, tags=["layer 1: parameter"])
    async def lock_parameter(req: LockParameterRequest, build: Build = Depends(load), who: str = Depends(owner)):
        param = Parameter(**req.model_dump(exclude={"force"}))
        previous = build.parameter.rule if build.parameter else None
        staled = protocol.lock_parameter(build, param, force=req.force)
        text = (
            f"Parameter locked: '{param.rule}' (first component: {param.first_component}, "
            f"{param.first_component_type.value})."
        )
        if param.rationale:
            text += f" Rationale: {param.rationale}"
        if previous:
            text += f" Replaced '{previous}'; {staled} component(s) and all expressions marked stale."
        build.record(f"user:{who}", "parameter_locked", text)
        return LockParameterResponse(build=view(store.builds.save(build)), components_marked_stale=staled)

    # ── layer 2: logic ──
    @app.post("/v1/builds/{build_id}/logic/deduce", response_model=DeduceResponse, tags=["layer 2: logic"])
    async def deduce(req: DeduceRequest, build: Build = Depends(load), who: str = Depends(owner)):
        """AI deduces components from the locked Parameter. They arrive as 'proposed'."""
        protocol.require_parameter(build)
        roles = roles_to_deduce(build, req.roles)
        if not roles:
            raise ProtocolViolation(
                "NOTHING_TO_DEDUCE", "Every required role is already filled. Name roles explicitly to add more."
            )
        result: LogicProposals = await ai.deduce_logic(build, roles)
        fresh = store.builds.get(who, build.id) or build  # re-read: the AI call may have taken a while
        if fresh.parameter is None or fresh.parameter.rule != build.parameter.rule:
            raise ProtocolViolation("PARAMETER_CHANGED", "The Parameter changed during deduction. Retry.")
        proposed = [
            Component(**p.model_dump(), status=ComponentStatus.proposed, contributed_by=ai.name)
            for p in result.components
        ]
        fresh.components.extend(proposed)
        fresh.record(ai.name, "logic_proposed", f"Deduction for roles {', '.join(r.value for r in roles)}. "
                     f"Reasoning: {result.reasoning}")
        for c in proposed:
            fresh.record(ai.name, "component_proposed", _describe(c))
        store.builds.save(fresh)
        return DeduceResponse(reasoning=result.reasoning, proposed=proposed, generated_by=ai.name)

    @app.post("/v1/builds/{build_id}/components", response_model=Component, status_code=201, tags=["layer 2: logic"])
    async def add_component(req: ComponentCreate, build: Build = Depends(load), who: str = Depends(owner)):
        """Add a component by hand (e.g. one team member's contribution)."""
        comp = Component(**req.model_dump())
        protocol.validate_component(build, comp)
        build.components.append(comp)
        build.record(f"user:{who}", "component_added", f"{comp.contributed_by} added {_describe(comp)}")
        store.builds.save(build)
        return comp

    @app.patch("/v1/builds/{build_id}/components/{component_id}", response_model=Component, tags=["layer 2: logic"])
    async def update_component(
        component_id: str, req: ComponentPatch, build: Build = Depends(load), who: str = Depends(owner)
    ):
        """Edit a component, or accept / reject a proposal via 'status'."""
        comp = build.component(component_id)
        if comp is None:
            raise HTTPException(404, {"code": "COMPONENT_NOT_FOUND", "message": f"No component '{component_id}'."})
        updated = comp.model_copy(update=req.model_dump(exclude_none=True))
        protocol.validate_component(build, updated, replacing=comp.id)
        build.components[build.components.index(comp)] = updated
        changes = req.model_dump(exclude_none=True)
        verb = changes.pop("status", None)
        parts = [f"status -> {verb.value}"] if verb else []
        parts += [f"{k} -> {v}" for k, v in changes.items()]
        build.record(f"user:{who}", "component_updated", f"[{comp.id}] {comp.role.value} '{comp.name}': {'; '.join(parts)}")
        store.builds.save(build)
        return updated

    @app.delete("/v1/builds/{build_id}/components/{component_id}", status_code=204, tags=["layer 2: logic"])
    async def delete_component(component_id: str, build: Build = Depends(load), who: str = Depends(owner)):
        comp = build.component(component_id)
        if comp is None:
            raise HTTPException(404, {"code": "COMPONENT_NOT_FOUND", "message": f"No component '{component_id}'."})
        build.components.remove(comp)
        build.record(f"user:{who}", "component_deleted", f"Removed {_describe(comp)}")
        store.builds.save(build)

    # ── coherence ──
    @app.get("/v1/builds/{build_id}/coherence", response_model=CoherenceReport, tags=["coherence"])
    async def coherence(build: Build = Depends(load)):
        """Deterministic coherence check. Free, instant, no AI."""
        return evaluate(build)

    @app.post("/v1/builds/{build_id}/audit", response_model=AuditResponse, tags=["coherence"])
    async def audit(build: Build = Depends(load), who: str = Depends(owner)):
        """Deterministic check plus an AI audit of whether the parts truly collide."""
        result = AuditResponse(deterministic=evaluate(build), ai=await ai.audit(build), generated_by=ai.name)
        fresh = store.builds.get(who, build.id) or build
        fresh.record(ai.name, "audit", f"Score {result.deterministic.score} ({result.deterministic.verdict}). "
                     f"{result.ai.summary}")
        store.builds.save(fresh)
        return result

    # ── layer 3: expression ──
    @app.post("/v1/builds/{build_id}/expressions", response_model=Expression, status_code=201, tags=["layer 3: expression"])
    async def render(req: RenderRequest, build: Build = Depends(load), who: str = Depends(owner)):
        protocol.require_logic_complete(build)
        fmt = req.format or DEFAULT_FORMAT[build.substrate]
        draft = await ai.render(build, fmt, req.instructions)
        fresh = store.builds.get(who, build.id) or build
        expr = Expression(
            format=fmt, title=draft.title, content=draft.content, instructions=req.instructions,
            generated_by=ai.name, coherence_score=evaluate(build).score,
            parameter_rule=build.parameter.rule,
        )
        fresh.expressions.append(expr)
        fresh.record(ai.name, "expression_rendered",
                     f"Rendered {fmt.value} '{expr.title}' [{expr.id}]"
                     + (f" with instructions: {req.instructions}" if req.instructions else "."))
        store.builds.save(fresh)
        return expr

    @app.get("/v1/builds/{build_id}/expressions", response_model=list[Expression], tags=["layer 3: expression"])
    async def list_expressions(build: Build = Depends(load)):
        return build.expressions

    # ── NEBRASKA 0.0 handshake, HVIL audits, Y³ analysis ──
    @app.post("/v1/analyze", response_model=ProvenanceReport, tags=["hvil"])
    async def analyze_text(req: AnalyzeRequest, _: str = Depends(owner)):
        """Y³-Axis provenance analysis of any text. Deterministic, no AI."""
        return analyze(req.text)

    @app.post("/v1/handshake", response_model=HandshakeResult, tags=["hvil"])
    async def handshake(req: HandshakeRequest, who: str = Depends(owner)):
        """Run Phases 1-3 (Grounding, Load Test, Ballast Purge) without generating anything."""
        probe = Audit(owner=who, axiom=req.axiom, prompt=req.prompt, source="generated")
        probe.record(f"user:{who}", "handshake_requested", f"Prompt: {req.prompt}")
        return evaluate_handshake(await ai.handshake(probe))

    @app.post("/v1/audits", response_model=Audit, status_code=201, tags=["hvil"])
    async def create_audit(req: AuditCreate, who: str = Depends(owner)):
        """Full cycle: handshake, Child/Physicist rounds, Gravity Test, Y³ analysis. Ends awaiting a ruling."""
        if req.compare and req.response:
            raise ProtocolViolation("COMPARE_REQUIRES_GENERATION",
                                    "A/B comparison needs a generated response; drop 'response' or 'compare'.")
        audit = await run_audit(ai, who, req.axiom, req.prompt, req.response, req.compare, req.max_rounds)
        return store.audits.save(audit)

    @app.get("/v1/audits", response_model=list[Audit], tags=["hvil"])
    async def list_audits(
        who: str = Depends(owner), limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)
    ):
        return store.audits.list(who, limit, offset)

    def load_audit(audit_id: str, who: str = Depends(owner)) -> Audit:
        audit = store.audits.get(who, audit_id)
        if audit is None:
            raise HTTPException(404, {"code": "AUDIT_NOT_FOUND", "message": f"No audit '{audit_id}'."})
        return audit

    @app.get("/v1/audits/{audit_id}", response_model=Audit, tags=["hvil"])
    async def get_audit(audit: Audit = Depends(load_audit)):
        return audit

    @app.post("/v1/audits/{audit_id}/ruling", response_model=Audit, tags=["hvil"])
    async def rule(req: RulingRequest, audit: Audit = Depends(load_audit), who: str = Depends(owner)):
        """The human decision. A later ruling replaces the current one; the transcript keeps both."""
        audit.ruling = RulingRecord(ruling=req.ruling, notes=req.notes, auditor=req.auditor)
        audit.record(f"user:{who}", "ruling",
                     f"{req.auditor} ruled {req.ruling.value}" + (f". Notes: {req.notes}" if req.notes else "."))
        return store.audits.save(audit)

    @app.get("/v1/audits/{audit_id}/transcript", response_model=list[TranscriptEntry], tags=["hvil"])
    async def audit_transcript(audit: Audit = Depends(load_audit)):
        return audit.transcript

    # ── transcript (the context anchor) ──
    @app.get("/v1/builds/{build_id}/transcript", response_model=list[TranscriptEntry], tags=["transcript"])
    async def get_transcript(build: Build = Depends(load), since: int = Query(0, ge=0)):
        """The build's append-only record. Every AI call on the build reads all of it first."""
        return [e for e in build.transcript if e.seq > since]

    @app.post("/v1/builds/{build_id}/notes", response_model=TranscriptEntry, status_code=201, tags=["transcript"])
    async def add_note(req: NoteCreate, build: Build = Depends(load), who: str = Depends(owner)):
        """Give direction (audience, constraints, decisions) that every later AI call must honour."""
        entry = build.record(f"user:{who}", "note", f"{req.author}: {req.text}")
        store.builds.save(build)
        return entry

    # ── export ──
    @app.get("/v1/builds/{build_id}/schematic", tags=["builds"], response_class=PlainTextResponse)
    async def schematic(build: Build = Depends(load)):
        """The build as a Markdown schematic, ready to paste into a doc or ticket."""
        report = evaluate(build)
        p = build.parameter
        out = [
            f"# {build.title}",
            f"Substrate: {build.substrate.value} · Mode: {build.mode.value} · "
            f"Coherence: {report.score}/100 ({report.verdict})",
            "",
            "## Layer 1: Parameter",
            f"**{p.rule}** (first component: {p.first_component}, {p.first_component_type.value})"
            if p else "_Not locked._",
            "",
            "## Layer 2: Logic",
        ]
        active = build.active_components()
        for c in sorted(active, key=lambda c: (list(ComponentRole).index(c.role), c.order or 0)):
            rule = f" — *{c.rule}*" if c.rule else ""
            order = f" #{c.order}" if c.order else ""
            out.append(f"- **{c.role.value}{order}: {c.name}**{rule}. {c.function}")
        if not active:
            out.append("_No accepted components._")
        if report.missing_roles:
            out.append(f"\nMissing: {', '.join(r.value for r in report.missing_roles)}")
        out += ["", "## Layer 3: Expression"]
        current = [e for e in build.expressions if not e.stale]
        out += [f"- {e.title} ({e.format.value}, {e.id})" for e in current] or ["_Not rendered._"]
        return "\n".join(out) + "\n"

    return app


app = create_app()
