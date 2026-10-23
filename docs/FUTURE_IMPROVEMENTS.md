# Future improvements

Long-term backlog for product ideas, real-world edge cases, customer-experience concerns and business logic that are **not yet committed steps**. Committed work lives in the plan (`docs/plan.md`, master copy `claude/Project_Plan.md` in the project); decisions live in `docs/decisions/ADRs.md` and the decisions log. Master copy: `claude/FUTURE_IMPROVEMENTS.md` in the project; the repo copy is `docs/FUTURE_IMPROVEMENTS.md`, synced when it changes (same convention as the plan).

Started 2026-10-20. Last updated 2026-10-23.

## How to read and maintain this file

**Status** (one per entry or capability):

| Status | Meaning |
| --- | --- |
| Idea | Worth remembering; not checked against customers, data or rules |
| Hypothesis | A claim we believe but have not tested (state how it would be tested) |
| Requirement | Confirmed by Chetan as a product direction; still not scheduled |
| Research | Needs investigation (rules, data, customers) before it can be designed |
| Planned | Has a step ID in the plan; link the step |
| Built | Only when that plan step's gate is met; link the evidence. Never set because an idea is documented or planned |

**Horizon:** v1.0 (Phases 0 to 3), Pilot (Phase 4), Later (Phase 5 or after).

**Rules for adding an idea**
1. Check this file, the plan, the ADRs and the decisions log first. If the idea is already covered, add a clarification only if it says something new.
2. A new entry gets the next ID (FI-NNN) and, where relevant: problem, example scenario, desired outcome, what already exists or is planned, possible approaches, dependencies, open questions.
3. Keep confirmed requirements, hypotheses and open decisions visibly apart.
4. Cross-reference plan steps and ADRs; do not change them from here. Moving an idea into the plan is a separate, reviewed decision.
5. If an idea exposes a correctness, safety, security or architecture problem in the **current** code, record it in the decisions log as a problem (P-number) and fix it in the normal flow. Do not hide it here.
6. Keep entries short. Split an entry when it grows past one screen.

## Index

| ID | Title | Status | Horizon | Depends on |
| --- | --- | --- | --- | --- |
| FI-001 | Customer-first recommendations, fair cost outcomes, experience-aware decisions | Requirement (direction); capabilities vary, see the table inside | v1.0 (parts) to Later | M13.3, `dd_invoice.py`, contract terms data, M21, M25 |
| FI-002 | Generator error types for the invoice weight and the invoice HTS | Idea | v1.0 | `synth.py`, `score.py`, M06 data hash, a decision by Chetan |
| FI-003 | Signed approval tokens for the broker write tools | Idea | v1.0 or Phase 4 | `mcp_writes.py`, ADR-033, M24 |

## Deferred plan steps

Plan steps that were postponed on purpose. They stay in the plan; this list only keeps the reason and the condition.

- **M12.1 GEPA deferred (not dropped), to be done later on a fresh held-out split.** (2026-10-22)

## Six things kept separate (applies to every entry)

These come from FI-001 but govern the whole product. A component may produce one of them; it must not quietly infer another.

| Concept | Question it answers | Produced by | Never inferred from |
| --- | --- | --- | --- |
| Operational cause | What does the evidence show blocked the container? | M13.3 delay-cause analysis (planned, ADR-021) | A time gap alone; a rating; model opinion |
| Contractual or legal liability | Who is responsible under the contract and the rules? | A human (coordinator, broker, legal), never the system | Operational cause alone |
| Financial outcome | What was charged, what is correct, what relief may apply? | Deterministic code with Decimal and effective-dated terms (`settlement.py`, `dd_invoice.py`) | Model memory; an assumed waiver |
| Service quality | How did each party perform against reasonable expectations? | Future measurement from verified events (FI-001 C5) | One case; unverified complaints |
| Customer experience | What did the customer actually go through (delay, cost, communication)? | Future record of the customer's own account plus case facts (FI-001 C6, C9) | Who was at fault |
| Recommendation quality | Was our proposal useful, feasible, compliant and well supported? | Evaluation of outcomes (FI-001 C8) | Whether the customer liked the result |

A customer can have a poor experience when no party is shown to be at fault. A negative rating is a feedback signal, not evidence of responsibility.

## FI-001 Customer-first recommendations, fair cost outcomes and experience-aware decisions

- **Status:** Requirement (product direction, confirmed by Chetan 2026-10-20). Each capability below has its own status.
- **Problem:** A customer is charged demurrage because a container stayed at the terminal past free time. The evidence may show the truck arrived on time and the terminal (operations, equipment, congestion or another terminal-side issue) delayed collection, yet the customer is still billed. Today's tools report the charge as unavoidable.
- **Example scenario:** Free time ends on day 4. Customs release on day 3; the trucker's appointment for day 4 is on record and the truck's gate-in is on record at 09:10, but the terminal shows the container "not available" until day 6. Demurrage for days 5 and 6 is invoiced to the importer.
- **Desired outcome:** The platform investigates, keeps the evidence, states plausible causes without unsupported blame, and proposes the best feasible outcome for the customer: not the easiest action for the software, and not only the lowest immediate charge.
- **Guardrails (requirements, apply to every capability):**
  - Never promise that a charge will be waived or refunded, and never assume a delay is recoverable.
  - Never recommend an action that breaks customs requirements, contractual obligations or other rules; customs actions still need a licensed broker.
  - The system never decides liability; it presents evidence for a human.
  - Every amount comes from code with Decimal and effective-dated terms; a missing term stops the calculation.
  - Every recommended action still goes through approval bound to the payload hash, idempotency keys and the audit log.
  - A rating or complaint is never, by itself, evidence that a party caused a delay.

**Capabilities**

| # | Capability | Status | Horizon | What exists or is planned | Notes |
| --- | --- | --- | --- | --- | --- |
| C1 | Evidence-backed D&D disputes | Planned in part | v1.0 draft; sending after pilot | `dd_invoice.py` checks FMC billing-rule timing and content (46 CFR 541); M13.3 supplies the cause evidence; design has `draft_dispute` (draft only, no send) | A dispute may cite only blockers M13.3 established |
| C2 | Identify potentially avoidable charges and their likely causes | Hypothesis | v1.0 (report only) | Design's value metric "D&D paid vs D&D avoidable"; M13.3 + settlement | Test: share of charged days with a confirmed blocker outside the customer's control, on synthetic scenarios, then pilot data |
| C3 | Check whether a waiver, extension, credit, refund or other legitimate relief may apply | Research | Pilot | Nothing yet | Needs contract and carrier/terminal tariff terms as effective-dated data, and the applicable rules (FMC; check the current status of the container-availability interpretive rule, 46 CFR 545.5) |
| C4 | Recommend actions that cut the customer's total cost and disruption | Idea | Pilot | Proposal builder lists actions and money at risk | Total cost = charges + downstream cost (stock-out, rebooking) that only the customer can supply |
| C5 | Compare options on cost, time, risk, reliability, compliance and experience | Idea | Later | Nothing yet | Scoring and weights in code, visible to the user; AI may explain, not decide; compliance is a hard filter, not a weight |
| C6 | Use historical service performance and reliable ratings when comparing eligible providers | Idea | Later | Nothing yet | Needs verified event history (M23, M25); minimum sample sizes; ratings kept internal |
| C7 | Account for the consequences of a poor customer experience, including justified negative feedback | Hypothesis | Later | Nothing yet | How to value churn or reputation risk is unknown; do not turn it into a fake precise amount |
| C8 | Transparent explanations: evidence, assumptions, trade-offs, uncertainty | Planned in part | v1.0 | Proposals keep facts, evidence and assumptions separate; unsupported-claim checker (design, E8); M13.3 alternative causes | Extend to recommendations: why this option over the others, and how sure we are |
| C9 | Learn from verified outcomes and customer feedback | Idea | Later | Human correction pairs stored from M16 review (D18 item 7) | Label outcomes (dispute won or lost, relief granted) separately from ratings; a negative rating never becomes a blame label |

- **Dependencies:** M13.3 and ADR-021 (cause); review fix B22 (container pickup ignored) before M13.3; contract terms data model (not planned yet); M21 customer discovery (what relief customers actually get, how disputes are decided); M23 real event sources; M25 pilot data for anything statistical.
- **Open questions:**
  1. Who is "the customer"? The platform's users are forwarders and brokers; the money is often the importer's. When the forwarder or its trucker caused the delay, whose interest does the recommendation serve, and how is that conflict shown?
  2. How is "best feasible outcome" measured, so recommendation quality can be evaluated (C8, C9)?
  3. Who sets the weights in C5, per customer or per case, and how are they audited?
  4. Where do ratings come from, how are they verified, and how are drivers' personal data protected (names on documents, DPDP and GDPR)?
  5. Are provider ratings ever shown outside the customer's own account? (Defamation and contract risk; default: no.)
  6. Which relief mechanisms exist in practice for the US first slice, and later India (M21 decides the market)?
- **Current-code issues found while recording this:** none new. Related issues already tracked: P52 (no delay-cause analysis yet, now M13.3) and review items B2, B3, B17 in R3 (proposals that recommend a needless or empty action), which affect recommendation quality.

## FI-002 Generator error types for the invoice weight and the invoice HTS

- **Status:** Idea (raised by the 17 Oct review; not started on purpose in R3b).
- **Problem:** `synth.py` puts the weight error only on the house B/L and the HTS error only on the entry draft. So the M06 scores (all 1.000) cannot see two cases that R3b fixed in `propose()`: the invoice holds the wrong weight (B2) and the invoice holds the wrong HTS (B3).
- **Example scenario:** packing list 1840, invoice 1480, house B/L 1840; or invoice HTS 8471.30.0100 with a correct entry draft 8471.50.0150.
- **Desired outcome:** two new injected error types, `INVOICE_WEIGHT` and `INVOICE_HTS`, with ground truth, and a proposal check in the scoring that no B/L correction (first case) and no classification write (second case) is proposed.
- **What already exists:** R3b has hand-built unit tests for both cases in `tests/test_workflow.py` (`TestBlCorrection`, `TestHtsAction`).
- **Why not now:** new error types change the generated bundles and so the M06 data hash (`e3858a9b...`), `results/m06_reconciliation.*`, the rendered set hash and the E1 inputs. That is a new data version (v2), which needs Chetan's decision.
- **Possible approach:** keep v1 as it is and add the two types in a v2 generator seed; re-run `make data`, `make score` and `make render` and record new hashes next to the old ones.
- **Open question:** should the v2 set replace v1 for E1, or stay a separate scoring set?

## FI-003 Signed approval tokens for the broker write tools

- **Status:** Idea (raised in M13.2; not built on purpose).
- **Problem:** the M13.2 approval token is `apr-<approval id>-<payload hash>`. It is a reference, not a secret: anyone who knows the approval id and the payload hash can build it (ADR-033). Safety comes only from the checks on the approval row (decision, revocation, case, tool, payload hash, role and licence, single use), so a caller that can reach the broker server and guess an approval id still cannot write more than was approved, but the token proves nothing about who holds it.
- **Desired outcome:** a token signed by the approval service (for example HMAC or a JWT with a managed key, short lifetime, audience = tool, subject = approval id), checked by the broker server before any row is read.
- **Why not now:** there is no key management yet and no token lifetime in the docs or code; both belong with the security work in M24. A lifetime must come from a written decision, not be invented.
- **Open question:** per-tenant keys, and whether single use plus revocation is still needed once tokens are short-lived (it is: a signed token does not replace the row checks).

## Change history

| Date | Change |
| --- | --- |
| 2026-10-20 | File created; FI-001 recorded |
| 2026-10-22 | Section "Deferred plan steps" added: M12.1 GEPA deferred, not dropped |
| 2026-10-23 | FI-002 added: generator error types for the invoice weight and the invoice HTS (not built in R3b) |
| 2026-10-23 | FI-003 added: signed approval tokens (M13.2 tokens are references, not secrets) |
