# Architecture Decision Records

## ADR-001 - Deterministic settlement library instead of LLM-written code
- **Status:** accepted (2026-10-07)
- **Context:** The original design had an agent write Python at run time ("PyChain WASM") to compute duty and demurrage.
- **Decision:** Settlement math lives in a versioned, unit-tested library. Agents call it as a tool. It uses `Decimal` with half-up rounding to cents.
- **Consequences:** The results are exact and repeatable, and they can be audited. New charge types need code plus tests, not a prompt.

## ADR-002 - Vectorless tree search for tariff classification
- **Status:** accepted for prototype; to be confirmed by experiment E2
- **Context:** The HTS is a strict hierarchy with legal notes. Vector similarity returns lookalike text, not legally relevant text.
- **Decision:** Navigate the tree level by level. A pluggable navigator (keyword now, LLM later) picks branches, and explicit constraint checks prune them. The output is a path with reasons. The rate comes from the rate table.
- **Consequences:** The path is explainable, and there's no embedding drift when the schedule changes. The cost is a few calls per lookup, cached per product.

## ADR-003 - Authorized browser automation only
- **Status:** accepted
- **Context:** The original design proposed CAPTCHA solving and residential proxies to get past terminal portal defences.
- **Decision:** Prefer MCP and APIs, including DCSA. Browser automation runs only on allowlisted portals with authorized accounts. A challenge pauses the session and hands it to a human.
- **Consequences:** Some portals stay manual until a partner integration exists. In return, there's no legal or terms-of-service exposure.

## ADR-004 - PostgreSQL as system of record for cases and audit
- **Status:** accepted for MVP
- **Decision:** Cases, approvals, executions and the hash-chained audit go in Postgres, with pgvector for text search. Neo4j is added only if experiment E3 shows a clear win. Shipments stay mastered in the TMS/ERP.

## ADR-005 - Durable workflow engine for cases
- **Status:** proposed for MVP
- **Decision:** Case lifecycles that wait hours or days run on Temporal. LangGraph handles agent reasoning inside a step. The prototype uses an explicit state machine with the same states.
