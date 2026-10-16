# START HERE: project context for any new chat or Claude Code session

Read this first. It replaces re-reading the old chats.

## Who I am and how to help me
- Chetan, 7th-semester engineering student, new to AI engineering. Goal: master every part of this project (concepts, trade-offs, code), land a top internship/job, and later turn it into a startup.
- In Claude Code: write all the code yourself, explain nothing while working, and record every step as a structured entry in PROGRESS.md (template in docs/plan.md, section 5). I learn from PROGRESS.md separately, in other chats.
- In learning chats: explain the concept simply, then why we chose it, then alternatives and trade-offs. Quiz me when I ask to "test me".
- Keep answers short unless I ask for depth. Point to the doc section instead of repeating it.

## The project in 5 lines
Autonomous Freight Exception & Customs Settlement Platform. When a shipping container is held or a charge is disputed, the platform collects the facts from carriers, terminals, broker software, ERP and documents, finds the problem, computes the money at risk, proposes a fix with evidence, gets human approval, executes it and verifies it, with a full audit trail.
Core rule: **AI reads and proposes; code computes and checks; humans approve.**

## Where everything is
- **Master design doc (Claude Doc, always the latest):** https://claude.ai/code/artifact/f908a3c7-ce9f-4849-a19f-8508eef62d31
  Key sections: Domain primer, Competitive landscape, Target architecture, Complete end-to-end architecture (build blueprint), AI vs deterministic boundary, Knowledge layer, JEPA/GEPA, Agents/MCP, Execution of one exception, Data model, Security, Evaluation plan, Synthetic test data design, Roadmap, Starter prototype.
- `claude/Freight_Platform_Complete_Documentation.md` in this project is an OLDER export (before 13 Oct 2026). The Claude Doc above is the master.
- Learning plan: `claude/Learning_and_Build_Plan.md` in this project.
- Chat guides (what to paste where): `claude/chats/1_Claude_Code_build.md`, `claude/chats/2_Mentor_learning.md`, `claude/chats/3_Design_decisions.md`.
- **Active plan: `claude/Project_Plan.md`** (phases, milestones M00 to M25, steps with gates). Progress is measured by gates passed, not dates. Copy it into the repo as `docs/plan.md`. The PROGRESS.md starting file is `claude/PROGRESS_template.md`.
- Repo: `freight-exception-copilot` (private GitHub repo on Chetan's own PC; the original zip is attached in the research chat). It contains docs/design.md (export of the master doc on 14 Oct), docs/plan.md, docs/START_HERE.md, docs/learning_plan.md and PROGRESS.md.
- Starter code inside it: `freight_exceptions/` (Python standard library only, 31 tests pass). Modules: models, containers (ISO 6346), rates (effective-dated), settlement (Decimal duty/MPF/HMF/demurrage), reconcile, tariff_tree (vectorless tree search), dd_invoice (FMC 46 CFR 541 checks), audit (hash chain), workflow (state machine, approvals, idempotency), cli. Its `CLAUDE.md` holds the engineering rules; `docs/decisions/ADRs.md` holds ADR-001 to ADR-005.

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

## Status (16 Oct 2026)
- Phase 0 (research, design doc, starter prototype): done.
- **Decision (16 Oct 2026): the plan is milestone-based, not date-based.** `claude/Project_Plan.md` replaces the 20-day sprint plan. Phases 0 to 3 (about 20 full days of work) produce Release v1.0, the resume version; Phases 4 and 5 are the pilot and production. A step is done when its gate is met; building may run at most one milestone ahead of learning.
- Next step: M01.1 (uv project), with M00.2 (domain primer, learn-only) alongside it.
- Open questions for the mentor: first slice (document mismatch vs D&D invoice first), US-only vs India from day one, Temporal in MVP or later. Milestone M21 (customer discovery) answers them with evidence.

## Progress log
`PROGRESS.md` in the repo holds Current position, the status board (Built and Learned for every step), gates, the Numbers ledger, the Learning backlog and one log entry per step. Format: docs/plan.md section 5.
