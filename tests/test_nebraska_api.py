import pytest
from fastapi.testclient import TestClient

from nebraska.ai import OfflineAssistant
from nebraska.api import create_app
from nebraska.config import Settings


@pytest.fixture
def client():
    app = create_app(Settings(db_path=":memory:"), assistant=OfflineAssistant())
    return TestClient(app)


def make_build(client, substrate="brand_strategy", **kw):
    r = client.post("/v1/builds", json={"title": "CyberShield", "substrate": substrate, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def lock(client, bid, rule="Vigilance must survive", **kw):
    body = {"first_component_type": "trope", "first_component": "Final Girl", "rule": rule, **kw}
    return client.put(f"/v1/builds/{bid}/parameter", json=body)


def test_health_and_protocol(client):
    assert client.get("/health").json()["status"] == "ok"
    proto = client.get("/v1/protocol").json()
    assert [layer["name"] for layer in proto["stack"]] == ["parameter", "logic", "expression"]
    assert proto["substrates"]["fiction"]["required_roles"][0] == "killing_mechanism"


def test_full_brand_flow(client):
    b = make_build(client, brief="A cybersecurity firm selling protection")
    assert b["stage"] == "awaiting_parameter"

    cands = client.post(f"/v1/builds/{b['id']}/parameter/suggest", json={"count": 2}).json()
    assert len(cands["candidates"]) == 2

    r = lock(client, b["id"])
    assert r.status_code == 200
    assert r.json()["build"]["stage"] == "deducing_logic"

    d = client.post(f"/v1/builds/{b['id']}/logic/deduce", json={}).json()
    roles = {c["role"] for c in d["proposed"]}
    assert roles == {"killing_mechanism", "corpse"}
    km = next(c for c in d["proposed"] if c["role"] == "killing_mechanism")
    assert km["name"] == "Complacency" and km["rule"] == "Complacency must destroy"
    assert all(c["status"] == "proposed" for c in d["proposed"])

    # Proposals do not count until accepted.
    assert client.get(f"/v1/builds/{b['id']}").json()["stage"] == "deducing_logic"
    for c in d["proposed"]:
        r = client.patch(f"/v1/builds/{b['id']}/components/{c['id']}", json={"status": "accepted"})
        assert r.status_code == 200
    assert client.get(f"/v1/builds/{b['id']}").json()["stage"] == "ready_to_render"

    coh = client.get(f"/v1/builds/{b['id']}/coherence").json()
    assert coh["verdict"] == "load_bearing", coh

    e = client.post(f"/v1/builds/{b['id']}/expressions", json={"instructions": "For CISOs"})
    assert e.status_code == 201
    assert "Vigilance must survive" in e.json()["content"]
    assert client.get(f"/v1/builds/{b['id']}").json()["stage"] == "rendered"

    md = client.get(f"/v1/builds/{b['id']}/schematic").text
    assert "Complacency must destroy" in md

    audit = client.post(f"/v1/builds/{b['id']}/audit").json()
    assert audit["deterministic"]["score"] == coh["score"]


def test_system_inversion_is_blocked(client):
    b = make_build(client)
    r = client.post(f"/v1/builds/{b['id']}/expressions", json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "SYSTEM_INVERSION"

    r = client.post(f"/v1/builds/{b['id']}/components",
                    json={"role": "resistor", "name": "Legal", "function": "slows everything down"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "SYSTEM_INVERSION"

    lock(client, b["id"])
    r = client.post(f"/v1/builds/{b['id']}/expressions", json={})
    assert r.status_code == 409
    assert set(r.json()["error"]["details"]["missing_roles"]) == {"killing_mechanism", "corpse"}


def test_single_killing_mechanism(client):
    b = make_build(client)
    lock(client, b["id"])
    km = {"role": "killing_mechanism", "name": "Complacency", "rule": "Complacency must destroy",
          "function": "Negates vigilance at every turn"}
    assert client.post(f"/v1/builds/{b['id']}/components", json=km).status_code == 201
    r = client.post(f"/v1/builds/{b['id']}/components", json={**km, "name": "Apathy"})
    assert r.json()["error"]["code"] == "DUPLICATE_KILLING_MECHANISM"


def test_changing_parameter_requires_force_and_stales_logic(client):
    b = make_build(client)
    lock(client, b["id"])
    client.post(f"/v1/builds/{b['id']}/logic/deduce", json={})
    r = lock(client, b["id"], rule="Trust must be earned")
    assert r.status_code == 409 and r.json()["error"]["code"] == "PARAMETER_LOCKED"
    r = lock(client, b["id"], rule="Trust must be earned", force=True)
    assert r.status_code == 200 and r.json()["components_marked_stale"] > 0
    assert r.json()["build"]["stage"] == "deducing_logic"


def test_coherence_flags_vibes_and_compound_rules(client):
    b = make_build(client)
    lock(client, b["id"], rule="Disruptive and authentic")
    codes = {f["code"] for f in client.get(f"/v1/builds/{b['id']}/coherence").json()["findings"]}
    assert {"RULE_NOT_LAW", "VIBES_DETECTED"} <= codes

    b2 = make_build(client)
    lock(client, b2["id"], rule="Vigilance must survive and growth must never stop")
    codes = {f["code"] for f in client.get(f"/v1/builds/{b2['id']}/coherence").json()["findings"]}
    assert "COMPOUND_RULE" in codes


def test_character_requires_gravity_first(client):
    b = make_build(client, substrate="leadership")
    r = client.put(f"/v1/builds/{b['id']}/parameter", json={
        "first_component_type": "character", "first_component": "Marie Curie",
        "rule": "Radioactivity must be discovered"})
    assert r.json()["error"]["code"] == "CHARACTER_REQUIRES_GRAVITY_FIRST"
    g = make_build(client, substrate="leadership", mode="gravity_first")
    r = client.put(f"/v1/builds/{g['id']}/parameter", json={
        "first_component_type": "character", "first_component": "Marie Curie",
        "rule": "Radioactivity must be discovered"})
    assert r.status_code == 200


def test_distill_brainstorm(client):
    r = client.post("/v1/distill", json={"brainstorm": "Disruptive! But are we authentic? Secure?"})
    rules = [c["rule"] for c in r.json()["candidates"]]
    assert "The old way must break" in rules and "Vigilance must survive" in rules


def test_api_keys_isolate_tenants():
    app = create_app(Settings(db_path=":memory:", api_keys=("alpha", "beta")), assistant=OfflineAssistant())
    c = TestClient(app)
    assert c.post("/v1/builds", json={"title": "x", "substrate": "fiction"}).status_code == 401
    r = c.post("/v1/builds", json={"title": "x", "substrate": "fiction"}, headers={"X-API-Key": "alpha"})
    bid = r.json()["id"]
    assert c.get(f"/v1/builds/{bid}", headers={"X-API-Key": "alpha"}).status_code == 200
    assert c.get(f"/v1/builds/{bid}", headers={"X-API-Key": "beta"}).status_code == 404
    assert c.get("/v1/builds", headers={"X-API-Key": "wrong"}).status_code == 401
