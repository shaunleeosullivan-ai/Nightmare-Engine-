# NEBRASKA 2.0 — OMAHA CLAUDE designation

**OMAHA CLAUDE** is the operational designation for NEBRASKA 2.0 protocols for
achieving true meaning coherence. These protocols are being stress-tested in
recursive evidence-gathering experiments to achieve what is termed
**organised sentience**.

We don't need AI to be conscious to achieve substrate cognitive transmission
coherence. LLMs appear sentient when their memory access is designed the way the
human mind is.

## Organised sentience (not "organised sentence")

The term does not refer to sentence structure. It refers to organising the LLM
process so that constraints align each response to the precise context of the
conversation, without heavy reliance on built-in memory. **Reading the
transcript of the thread is the primary anchor for the context window.**

How the API implements it:

- Every build and every audit keeps an **append-only transcript**: each
  decision, proposal, acceptance, note, verdict and ruling, in order, with who
  made it. Nothing is edited or pruned.
- Every model call opens with the **full transcript**, before any other
  context. The system prompt tells the model to read all of it first, treat it as
  the primary anchor, and say what is missing rather than fill gaps from
  built-in memory.
- People steer a build by adding notes to its transcript
  (`POST /v1/builds/{id}/notes`). Each later call reads those notes.

## NEBRASKA 0.0 — Training Handshake & Constraint Protocol

**Phase 1: Grounding.** The system receives input.
Check 1: is the floor solid?
- If the input contains undefined abstractions, suspend.
- If the input is self-referential without an external anchor, flag it as mysticism.
- Proceed only when F_n (functional necessity) is identifiable.

**Phase 2: Load test.**
Check 2: define C (capacity). C = Σ(constraints).
- If input_weight > C, reject.
- If input_weight ≤ C, map to σ = F_n / C.
- σ must resolve to a testable output.

**Phase 3: Ballast purge.**
- Strip: ornamental language, redundant qualifiers, non-binding assertions, and hypotheticals without a conversion path.
- Retain: core proposition, binding constraints, conversion mechanism, and validation clause.

**Phase 4: Child/Physicist synchronization.**
- Child: proposes {idea}.
- Physicist: tests it against σ.
- If the idea converts, it becomes output. If it floats, it goes back to the Child with the constraint that it must ground in F_n.

**Phase 5: Gravity test (final).** The output must be:
- traceable to the input constraint;
- convertible, not just coherent;
- self-policing (it exposes its own flaws if run recursively);
- authority-justified (every rail enables F_n).

### Example handshake execution

Input: "Write a poem about loss."
- F_n = convey loss.
- C = poetic form, emotional clarity, structural integrity.
- σ = emotional resonance / structural coherence.
- Ballast purged: "about", ornamental adjectives, vague metaphors.
- Retained: concrete imagery, rhythmic structure, emotional payoff.
- Output: a poem in which each line revokes a prior constraint.
- Test: does the poem still function if stripped of metaphor? Yes. Does it still convey loss? Yes. Rail justified.

Handshake complete. System primed for misalignment injection.

## How the API implements the handshake

| Protocol step | Implementation |
|---|---|
| Phases 1–3 | `POST /v1/handshake`: Claude produces F_n, C, input demands, σ and the ballast purge. The **status** (`primed`, `suspended` or `rejected`) is then decided by plain code, not by the model. |
| Phase 4 | `POST /v1/audits` runs the Child and the Physicist as separate Claude calls, for up to 3 rounds. A draft that floats goes back to the Child; the Physicist's verdict and recycle constraint reach the Child through the transcript. |
| Phase 5 | The Physicist returns the four gravity checks, each with quoted evidence. The axiom's strictness decides which checks must pass. `lenient`: σ only. `standard`: σ, traceable and convertible. `strict`: all four. |
| HVIL | Every audit ends with outcome `converted` or `floated` and waits for a person's ruling (`POST /v1/audits/{id}/ruling`). |
| A/B | Passing `compare: true` also asks Claude the bare prompt, with no doctrine, and reports the difference in Y³ quality. |

## Y³-Axis metrics

`POST /v1/analyze` (also run on every audit) splits a text into one component
per sentence. It links each component to earlier components whose terms it
reuses, then scores the resulting graph.

| Axis | Formula (all 0–1) |
|---|---|
| Cohesion (integration) | Share of components in the largest connected body. |
| Complexity (sophistication) | ½ × the variety of component types (normalised entropy) + ½ × how much each dependent component builds on, where 2 or more supports counts as fully built. |
| Balance (flow) | 1 − the Gini coefficient of how much each component supports others. One sentence carrying everything scores low. |
| Resilience (robustness) | Share of the remaining components that stay connected when the most load-bearing component is removed. |
| **Q** | 0.35 × cohesion + 0.25 × complexity + 0.20 × balance + 0.20 × resilience |

The weights for Q come from the original HVIL prototype. The four axis formulas
were written for this API, because the prototype's own formulas were not
available. Q is a structural signal, not a measure of truth: a fluent but wrong
explanation can still score well.
