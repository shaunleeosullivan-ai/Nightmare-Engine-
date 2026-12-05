# NEBRASKA 1.0 — Narrative Engineering API

An AI-assisted API that runs the NEBRASKA 1.0 protocol. You lock one unbreakable
rule (**Parameter**), deduce the machine that rule demands (**Logic**), and only
then render it (**Expression**). The server enforces the order of operations.
Building out of order returns `409 SYSTEM_INVERSION`.

Claude assists at every layer, but it only **proposes**. Every AI-generated
component arrives with `status: "proposed"`. Nothing counts toward the schematic
until a person accepts it.

## Quick start

```bash
pip install -r requirements-nebraska.txt
uvicorn nebraska.api:app --reload
open http://localhost:8000/docs        # interactive OpenAPI docs
```

The API runs without model credentials. It then uses a deterministic **offline
engine**, which produces rough schematics. To use Claude, sign in with
`ant auth login` or set `ANTHROPIC_API_KEY`, and set `NEBRASKA_AI_PROVIDER=claude`.
With the default `auto` setting, the server switches to Claude when it sees
`ANTHROPIC_API_KEY`.

Docker:

```bash
docker build -t nebraska-api .
docker run -p 8000:8000 -v nebraska-data:/data \
  -e NEBRASKA_API_KEYS=key-one,key-two -e ANTHROPIC_API_KEY=... nebraska-api
```

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `NEBRASKA_API_KEYS` | *(empty)* | Comma-separated client keys, sent as `X-API-Key`. Each key is a separate tenant. If this is empty and `NEBRASKA_ENV` is not `production`, auth is off (dev mode). |
| `NEBRASKA_ENV` | `development` | `production` forces auth on. |
| `NEBRASKA_DB` | `nebraska.db` | SQLite path. |
| `NEBRASKA_AI_PROVIDER` | `auto` | `auto`, `claude` or `offline`. |
| `NEBRASKA_MODEL` | `claude-opus-5-5` | Claude model ID. |
| `NEBRASKA_EFFORT` | `high` | `low`, `medium`, `high`, `xhigh` or `max`. Sets reasoning depth and token spend. |
| `NEBRASKA_CORS_ORIGINS` | `*` | Comma-separated allowed origins. |

## The flow

```
POST /v1/builds                           create a build (substrate + brief)
POST /v1/builds/{id}/parameter/suggest    AI: Parameter candidates          ┐ Layer 1
PUT  /v1/builds/{id}/parameter            lock the rule                     ┘
POST /v1/builds/{id}/logic/deduce         AI: propose missing components    ┐
PATCH /v1/builds/{id}/components/{cid}    accept / reject / edit            │ Layer 2
POST /v1/builds/{id}/components           add a part by hand (team input)   ┘
GET  /v1/builds/{id}/coherence            deterministic score, no AI
POST /v1/builds/{id}/audit                deterministic + AI audit
POST /v1/builds/{id}/expressions          AI: render (409 until logic done)   Layer 3
GET  /v1/builds/{id}/schematic            Markdown export
POST /v1/distill                          brainstorm vibes → Parameter candidates (stateless)
GET  /v1/protocol                         machine-readable protocol description

GET  /v1/builds/{id}/transcript           the build's append-only record (?since=seq)
POST /v1/builds/{id}/notes                give direction every later AI call must honour

POST /v1/analyze                          Y³ provenance metrics for any text (no AI)
POST /v1/handshake                        NEBRASKA 0.0 phases 1–3 on a prompt
POST /v1/audits                           full HVIL cycle: handshake → Child/Physicist → gravity test
GET  /v1/audits, /v1/audits/{id}          list / read audits
POST /v1/audits/{id}/ruling               the human decision
GET  /v1/audits/{id}/transcript           the audit's append-only record
```

### Transcript anchor (organised sentience)

Every build and audit keeps an append-only transcript, and every Claude call
reads the whole transcript before anything else. Notes you add
(`POST /v1/builds/{id}/notes`, e.g. "Audience is CISOs; no fear-mongering") are
part of it, so later suggestions, deductions and renders follow them. See
[NEBRASKA_2_PROTOCOL.md](NEBRASKA_2_PROTOCOL.md).

### HVIL audits (NEBRASKA 0.0 handshake)

```bash
curl -s $H -X POST localhost:8000/v1/audits -d '{
  "prompt": "Explain how gradient descent works in machine learning",
  "compare": true
}'
# axiom defaults to the Technical Clarity Standard; pass "axiom": {...} for your own.
# pass "response": "..." to audit existing text instead of generating it.

curl -s $H -X POST localhost:8000/v1/audits/$AUDIT/ruling \
  -d '{"ruling":"approved_with_modifications","notes":"Add a citation","auditor":"Sam"}'
```

The response includes the handshake (F_n, C, σ, purged ballast), each
Child/Physicist round with its gravity checks, Y³ metrics for the final text,
the ballast left in it, the A/B comparison if requested, and the transcript.
Without model credentials, audits still run the handshake and score a submitted
`response`; generation needs Claude.

### Substrates and their required logic

| Substrate | Required accepted roles before rendering | Default render |
|---|---|---|
| `fiction` | killing_mechanism, corpse, resistor, reactor | `story_outline` |
| `brand_strategy` | killing_mechanism, corpse | `brand_narrative` |
| `training` | killing_mechanism | `training_module` |
| `alignment` | killing_mechanism, inciter, resistor | `alignment_brief` |
| `leadership` | killing_mechanism, resistor, reactor | `leadership_story` |

Other roles: `misleading_clue` and `wounded_bear` (training devices) can be added
to any build.

### Guarantees the server enforces

- No Logic before a Parameter is locked, and no Expression before the required roles are accepted (`SYSTEM_INVERSION`).
- Exactly one accepted Killing Mechanism (`DUPLICATE_KILLING_MECHANISM`).
- Changing a locked Parameter requires `force: true`. Every component and expression deduced from the old rule is then marked stale (`PARAMETER_LOCKED`).
- A `character` first component requires a `gravity_first` build, which is the advanced protocol (`CHARACTER_REQUIRES_GRAVITY_FIRST`).

### Coherence findings

`GET /coherence` scores a build from 0 to 100. Each error costs 20 points and
each warning costs 7. A score of 80 or more is `load_bearing`, 50 or more is
`unstable`, and anything lower is `entropic`. The checks:
`RULE_NOT_LAW` (no modal verb), `VIBES_DETECTED` (adjectives in a rule),
`COMPOUND_RULE`, `RULE_TOO_LONG`, `MISSING_ROLE`, `COMPONENT_WITHOUT_FUNCTION`,
`KILLING_MECHANISM_WITHOUT_RULE`, `NO_COLLISION`, `CORPSE_SEQUENCE_UNDEFINED`,
`STALE_COMPONENTS`.

## Example: the cybersecurity brand (white paper §3.1)

```bash
H='-H X-API-Key:key-one -H Content-Type:application/json'
B=$(curl -s $H -X POST localhost:8000/v1/builds \
  -d '{"title":"CyberShield","substrate":"brand_strategy","brief":"Security firm"}' | jq -r .id)

curl -s $H -X PUT localhost:8000/v1/builds/$B/parameter -d '{
  "first_component_type":"trope","first_component":"Final Girl → Vigilant IT Manager",
  "rule":"Vigilance must survive"}'

curl -s $H -X POST localhost:8000/v1/builds/$B/logic/deduce -d '{}'
# → killing_mechanism "Complacency" (rule "Complacency must destroy") + escalating corpses
# accept each with PATCH .../components/{cid} {"status":"accepted"}, then:

curl -s $H -X POST localhost:8000/v1/builds/$B/expressions \
  -d '{"instructions":"One page for CISOs, no fear-mongering"}'
```

## Errors

Every error uses the same envelope:

```json
{"error": {"code": "SYSTEM_INVERSION", "message": "...", "details": {"next_step": "PUT /v1/builds/.../parameter"}}}
```

| Status | Codes |
|---|---|
| 401 | `UNAUTHORIZED` |
| 404 | `BUILD_NOT_FOUND`, `COMPONENT_NOT_FOUND`, `AUDIT_NOT_FOUND` |
| 409 | protocol violations listed above, `NOTHING_TO_DEDUCE`, `PARAMETER_CHANGED`, `COMPARE_REQUIRES_GENERATION` |
| 422 | `INVALID_REQUEST`, `AI_REFUSED` |
| 429 | `AI_RATE_LIMITED` |
| 502 / 503 | `AI_ERROR` / `AI_UNAVAILABLE` |

## How the AI layer works

- `nebraska/prompts.py` holds the doctrine system prompt, which encodes the white
  paper's rules. It is byte-stable so it can be prompt-cached.
- `nebraska/ai.py` calls Claude with **structured outputs**. Every response is
  validated against a Pydantic schema before the protocol engine sees it.
  Requests opt into server-side refusal fallbacks (`fallbacks: "default"`). A
  refusal becomes `422 AI_REFUSED` rather than a crash.
- The protocol engine (`nebraska/protocol.py`) is plain deterministic code. It
  holds the rules. The model never decides what is allowed.

## Not built yet

- Per-key rate limiting and usage metering for billing. Today, any valid key can
  make unlimited model calls.
- Streaming renders (Server-Sent Events) for long Layer 3 output.
- Shared multi-user builds with roles. Today, each API key owns its builds.
- Postgres in place of SQLite for horizontal scaling.
