# START HERE: project context for any new chat or Claude Code session

Read this first. It replaces re-reading the old chats.

## Who I am and how to help me
- Chetan, 7th-semester engineering student, new to AI engineering. Goal: master every part of this project (concepts, trade-offs, code), land a top internship/job, and later turn it into a startup.
- Teach before you build: explain the concept in simple words, then why we chose it, then the alternatives and trade-offs. Let me write the core logic myself; you review it. Use a short quiz at the end of a topic when I ask to "test me".
- Keep answers short unless I ask for depth. Point to the doc section instead of repeating it.

## The project in 5 lines
Autonomous Freight Exception & Customs Settlement Platform. When a shipping container is held or a charge is disputed, the platform collects the facts from carriers, terminals, broker software, ERP and documents, finds the problem, computes the money at risk, proposes a fix with evidence, gets human approval, executes it and verifies it, with a full audit trail.
Core rule: **AI reads and proposes; code computes and checks; humans approve.**

## Where everything is
- **Master design doc (Claude Doc, always the latest):** https://claude.ai/code/artifact/f908a3c7-ce9f-4849-a19f-8508eef62d31
  Key sections: Domain primer, Competitive landscape, Target architecture, Complete end-to-end architecture (build blueprint), AI vs deterministic boundary, Knowledge layer, JEPA/GEPA, Agents/MCP, Execution of one exception, Data model, Security, Evaluation plan, Synthetic test data design, Roadmap, Starter prototype.
- `claude/Freight_Platform_Complete_Documentation.md` in this project is an OLDER export (before 13 Oct 2026). The Claude Doc above is the master.
- Learning plan: `claude/Learning_and_Build_Plan.md` in this project.
- **Active plan: `claude/20_Day_Sprint_Plan.md` (19 Oct to 7 Nov 2026).** Claude Code builds, Chetan reviews and learns each day. Copy it into the repo as `docs/sprint.md`.
- Starter code: `freight_exception_starter/` (Python standard library only, 31 tests pass). Modules: models, containers (ISO 6346), rates (effective-dated), settlement (Decimal duty/MPF/HMF/demurrage), reconcile, tariff_tree (vectorless tree search), dd_invoice (FMC 46 CFR 541 checks), audit (hash chain), workflow (state machine, approvals, idempotency), cli. Its `CLAUDE.md` holds the engineering rules; `docs/decisions/ADRs.md` holds ADR-001 to ADR-005.

## Decisions already made (do not reopen without a reason)
1. Money and dates are computed by tested Python with Decimal from effective-dated rate tables. Never from model memory. A missing rate stops the calculation.
2. Tariff classification uses vectorless tree search over the HTS with explicit legal-note constraints; the broker confirms.
3. Every extracted value carries document, page, bounding box and confidence.
4. Writes need approval bound to the payload hash plus an idempotency key; customs actions need a licensed broker. Never blind-retry a write.
5. Browser automation only on authorized portals; no CAPTCHA solving or proxy evasion; human handoff.
6. Postgres is the system of record (pgvector for text search); Neo4j only if experiment E3 wins.
7. Temporal for durable case workflows, LangGraph for reasoning inside a step. Prototype uses a plain state machine.
8. MCP for tools; DCSA APIs first, then EDI, portals last.
9. GEPA (DSPy) tunes AI-step prompts offline using rule-check feedback (experiment E8). JEPA is a research track only (E6).
10. Synthetic and public data only in the repo; real data only in a consented pilot.

## Status (14 Oct 2026)
- Research, design doc and starter prototype: done.
- **Decision (14 Oct 2026, updated): 20-day resume sprint, 19 Oct to 7 Nov 2026, full-time (no exams).** Claude Code builds; Chetan reviews, runs, breaks and explains each step. The plan with daily tasks, cut order and resume bullets is `claude/20_Day_Sprint_Plan.md`; it replaces the narrower sprint in section 0 of the Learning plan.
- After the sprint: deepen the learning stages in the Learning plan, scale the evaluation sets, then the pilot.
- Open questions for the mentor: first slice (document mismatch vs D&D invoice first), US-only vs India from day one, Temporal in MVP or later.

## Progress log
Update `PROGRESS.md` in the repo after each session: date, what was learned, what was built, what is next.
