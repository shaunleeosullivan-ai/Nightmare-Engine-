"""Transcript anchor, Y³ provenance, Handshake 0.0 and HVIL audits."""

import asyncio
import json

import anthropic
import httpx2
import pytest
from fastapi.testclient import TestClient

from nebraska.ai import ClaudeAssistant, OfflineAssistant
from nebraska.api import create_app
from nebraska.config import Settings
from nebraska.domain import Build, Substrate
from nebraska.handshake import Axiom, DEFAULT_AXIOM, run_audit
from nebraska.prompts import build_context
from nebraska.provenance import analyze

GRADIENT = (
    "Gradient descent is an optimization algorithm used to minimize a loss function. "
    "The algorithm works by adjusting parameters in the direction that reduces the loss. "
    "It calculates the gradient of the loss function with respect to each parameter. "
    "Therefore, moving against the gradient decreases the loss. "
    "However, it only finds a local minimum unless the loss function is convex."
)


@pytest.fixture
def client():
    return TestClient(create_app(Settings(db_path=":memory:"), assistant=OfflineAssistant()))


# ── transcript anchor ──


def test_transcript_records_every_step_and_leads_the_context(client):
    b = client.post("/v1/builds", json={"title": "T", "substrate": "brand_strategy"}).json()
    client.put(f"/v1/builds/{b['id']}/parameter", json={
        "first_component_type": "trope", "first_component": "Final Girl", "rule": "Vigilance must survive"})
    client.post(f"/v1/builds/{b['id']}/logic/deduce", json={})
    note = client.post(f"/v1/builds/{b['id']}/notes", json={"text": "Audience is CISOs", "author": "Dana"})
    assert note.status_code == 201

    kinds = [e["kind"] for e in client.get(f"/v1/builds/{b['id']}/transcript").json()]
    assert kinds[:3] == ["build_created", "parameter_locked", "logic_proposed"]
    assert "component_proposed" in kinds and kinds[-1] == "note"
    seqs = [e["seq"] for e in client.get(f"/v1/builds/{b['id']}/transcript").json()]
    assert seqs == list(range(1, len(seqs) + 1))
    assert client.get(f"/v1/builds/{b['id']}/transcript?since={seqs[-2]}").json()[0]["seq"] == seqs[-1]

    build = Build(owner="t", title="T", substrate=Substrate.fiction)
    build.record("user:t", "note", "Keep it under 300 words")
    ctx = build_context(build)
    assert ctx.startswith("<transcript>") and ctx.index("Keep it under 300 words") < ctx.index("<build>")


# ── Y³ provenance ──


def test_provenance_separates_structured_from_disjointed_text():
    good = analyze(GRADIENT)
    bad = analyze("Our brand is bold. Customers love SLA guarantees. The weather was nice in March.")
    assert good.y3_metrics.overall_quality > 0.6 > bad.y3_metrics.overall_quality
    assert good.orphaned_components == [] and len(bad.orphaned_components) == 3
    assert any(g.type == "undefined_acronym" and "SLA" in g.terms for g in bad.logical_gaps)


def test_used_before_defined_gap():
    r = analyze("Overfitting ruins models in production. Overfitting is a failure to generalize beyond training data.")
    assert any(g.type == "used_before_defined" for g in r.logical_gaps)


def test_analyze_endpoint(client):
    r = client.post("/v1/analyze", json={"text": GRADIENT}).json()
    assert set(r["y3_metrics"]) >= {"cohesion", "complexity", "balance", "resilience", "overall_quality"}


# ── handshake & HVIL (offline engine) ──


def test_handshake_primes_and_suspends(client):
    ok = client.post("/v1/handshake", json={"prompt": "Write a poem about loss"}).json()
    assert ok["status"] == "primed" and ok["functional_necessity"] == "convey loss"
    assert ok["capacity"] == 4 and ok["designation"].startswith("OMAHA CLAUDE")
    bad = client.post("/v1/handshake", json={"prompt": "Channel the essence of the universe"}).json()
    assert bad["status"] == "suspended"


def test_load_test_rejects_overweight_input(client):
    axiom = {"statement": "Be brief", "constraints": ["One paragraph"]}
    r = client.post("/v1/handshake", json={"axiom": axiom, "prompt": "Explain tides, and eclipses, and seasons"})
    assert r.json()["status"] == "rejected"


def test_audit_submitted_response_then_human_ruling(client):
    r = client.post("/v1/audits", json={"prompt": "Explain how gradient descent works", "response": GRADIENT})
    assert r.status_code == 201
    audit = r.json()
    assert audit["source"] == "submitted" and len(audit["rounds"]) == 1
    assert audit["outcome"] in ("converted", "floated") and audit["provenance"]["y3_metrics"]
    assert audit["ruling"] is None and audit["transcript"][-1]["kind"] == "awaiting_ruling"

    ruled = client.post(f"/v1/audits/{audit['id']}/ruling",
                        json={"ruling": "approved_with_modifications", "notes": "Cite a source", "auditor": "Sam"})
    assert ruled.json()["ruling"]["ruling"] == "approved_with_modifications"
    assert client.get(f"/v1/audits/{audit['id']}/transcript").json()[-1]["kind"] == "ruling"
    assert len(client.get("/v1/audits").json()) == 1


def test_compare_requires_generation(client):
    r = client.post("/v1/audits", json={"prompt": "Explain tides", "response": "Tides...", "compare": True})
    assert r.json()["error"]["code"] == "COMPARE_REQUIRES_GENERATION"


# ── full cycle through the real SDK against a mocked Claude ──


def _msg(text):
    return {"id": "m", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": [{"type": "text", "text": text}], "stop_reason": "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1}}


def _check(passed):
    return {"passed": passed, "evidence": "quoted"}


def test_claude_audit_cycle_recycles_floating_draft_and_compares():
    calls = []

    def handler(request):
        body = json.loads(request.content)
        content = body["messages"][0]["content"]
        props = body.get("output_config", {}).get("format", {}).get("schema", {}).get("properties", {})
        if "format" not in body.get("output_config", {}):
            calls.append("ungoverned")
            assert "system" not in body
            return httpx2.Response(200, json=_msg("Plain answer. Unrelated sentence here."))
        assert content.startswith("<transcript>")  # the anchor comes first, every call
        assert "OMAHA CLAUDE" in body["system"][0]["text"]
        if "grounding" in props:
            calls.append("handshake")
            out = {
                "grounding": {"floor_solid": True, "functional_necessity": "explain gradient descent",
                              "undefined_abstractions": [], "mysticism_flags": []},
                "load_test": {"capacity_constraints": ["No undefined terms", "Precision"],
                              "input_demands": ["explain gradient descent"], "sigma_numerator": "explanation",
                              "sigma_denominator": "clarity", "sigma_test": "Is every term defined?"},
                "ballast_purge": {"stripped": [], "core_proposition": "explain", "binding_constraints": [],
                                  "conversion_mechanism": "draft then test", "validation_clause": "clarity"},
            }
        elif "converts" in props:
            n = calls.count("physicist") + 1
            calls.append("physicist")
            if n == 2:
                assert "must define 'gradient'" in content  # round-1 verdict is in the transcript
            out = {"converts": n == 2, "sigma_result": "r", "failures": [] if n == 2 else ["undefined term"],
                   "recycle_constraint": "" if n == 2 else "must define 'gradient'",
                   "gravity": {k: _check(n == 2) for k in
                               ("traceable", "convertible", "self_policing", "authority_justified")}}
        else:
            calls.append("child")
            out = {"content": GRADIENT}
        return httpx2.Response(200, json=_msg(json.dumps(out)))

    client = anthropic.AsyncAnthropic(api_key="k", max_retries=0, http_client=anthropic.DefaultAsyncHttpxClient(
        transport=httpx2.MockTransport(handler)))
    ai = ClaudeAssistant(model="claude-opus-5-5", effort="high", client=client)
    audit = asyncio.run(run_audit(ai, "o", Axiom(**DEFAULT_AXIOM), "Explain gradient descent", None, True, 3))

    assert calls == ["handshake", "child", "physicist", "child", "physicist", "ungoverned"]
    assert audit.outcome == "converted" and [r.passed for r in audit.rounds] == [False, True]
    assert audit.comparison.quality_delta > 0
