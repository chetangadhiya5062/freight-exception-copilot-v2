# Learning and Build Plan: from beginner to owning this project

Written 14 Oct 2026 for Chetan (7th semester, new to AI engineering). Assumes about 25 hours a week. With 15 hours a week, multiply every duration by about 1.6.

## 0. Current focus: Release v1.0 (Phases 1 to 3 of the project plan)

The build plan is `claude/Project_Plan.md`: phases, milestones and steps, each with a gate. Progress is measured by gates passed, not dates, and this plan replaces the 20-day sprint table. Claude Code builds one step per session, and you run the learning loop below on each milestone. A milestone counts as Learned only after the Mentor quiz (8/10 or better), the break-it exercise and your notes. After Release v1.0, continue with the stages in section 3 and Phase 4 of the plan.

## 1. The method: learn by building, one component at a time

Use the same five-step loop for every component of the project:

1. **Read** the section of the design doc that covers the component. The design doc is the master project document, "Autonomous Freight Exception & Customs Settlement Platform — Complete Project Documentation" (the Claude Doc); a copy is `docs/design.md` in your repo, so Claude Code can read it too.
2. **Learn the concept** in the Mentor chat (a new chat you start inside the Freight Forwarding project and name "Mentor – <topic>"; see section 5), from zero, using this project as the example (prompt templates in section 6).
3. **Let Claude Code build it** in Ubuntu. It writes all the code and records the work in PROGRESS.md; you run it and read the code.
4. **Break it on purpose:** change an input, remove a check, inject a failure. See what fails and why.
5. **Explain it back:** write 5 to 10 lines in `notes/<topic>.md` covering what it is, why we chose it, the alternatives and their trade-offs, and how it fails. If you can't explain it, you don't own it yet.

The doc tells you *what* the project is. The loop is how you come to *own* it.

## 2. Setup

### Claude app (chat)
- Keep all project chats inside the **Freight Forwarding** project, so every chat can see the project files.
- Add the project instructions (Project settings, then Instructions). Paste this:
  > I am a beginner learning AI engineering by building this project. Read claude/00_START_HERE_project_context.md first. Teach before building: explain simply, then why, then alternatives and trade-offs. Keep answers short unless I ask for depth. Point to doc sections instead of repeating them.
- In Settings, turn on memory or "reference past chats" if your plan offers it. Even so, the START HERE file is the reliable way to carry context.
- Use separate chats with clear names (see section 5). Start a new chat when one gets long; long chats cost more on every message.

### Ubuntu machine
- Use Ubuntu 24.04 (native, or WSL2 on Windows). Install: `git`, `python3` (3.12), `uv` (Python package and venv manager), `docker` + docker compose, `node` (needed later for the web app), VS Code.
- Install Claude Code using the current instructions at docs.claude.com (Claude Code, then Setup), and sign in with your Claude account.
- Put the starter on GitHub as a private repo: copy `freight_exception_starter/` into it, run `python -m unittest discover -s tests -v`, then commit. Add `docs/design.md` (an export of the Claude Doc) and `PROGRESS.md`.

### Claude Code habits that save tokens
- `CLAUDE.md` in the repo is read automatically each session. Keep it short (rules plus where things are). It already exists; add one line: "Claude Code writes all the code. Do not explain anything while working. After each step, add a structured entry to PROGRESS.md using the template in docs/plan.md (section 5). The user learns from PROGRESS.md separately."
- **PROGRESS.md format:** see `docs/plan.md` section 5 (Current position, Status board, Gates, Numbers ledger, Learning backlog, and one log entry per step). The starting file is `claude/PROGRESS_template.md` in the project.
- Use **plan mode** before any change: Claude proposes and you approve. Read every plan.
- Run one task per session, and use `/clear` between unrelated tasks. Point Claude to files instead of pasting their contents.
- **Claude Code never commits.** After each task it writes a ready commit message to `.commit-msg` (for example `feat(M03.2): add Postgres schema and Alembic migrations`, plus the files and test count). You commit with one command: `./scripts/commit.sh`. It shows the changed files and the message, runs the tests, asks y/N, then commits and pushes to GitHub. One step = one commit, so the history stays clean and readable.

## 3. What to learn, in order

Each stage lists what to learn, where to learn it, and what you build in this project to prove it.

| Stage | Learn | Where to learn | Prove it by building | Time |
| --- | --- | --- | --- | --- |
| 0. Tools | Linux shell, git and GitHub, Python (functions, classes, dataclasses, typing, Decimal, datetime), venv/uv, unit tests | Python official tutorial; Missing Semester (MIT) for shell and git; the starter's own tests | Run and read the whole starter; write 5 new tests for settlement.py | 2 weeks |
| 1. Domain | Shipment lifecycle, B/L, invoice, packing list, customs entry, HTS, holds, demurrage and detention, FMC billing rule, ABI/ACE, EDI, DCSA | The doc's Domain primer, Glossary and connection sections; CBP and FMC public pages; DCSA website | Explain the MSCU8849201 scenario out loud with no notes; write notes/domain.md | 1 week (alongside stage 0) |
| 2. Backend basics | HTTP and REST, JSON, FastAPI, Pydantic, SQL and Postgres (tables, joins, transactions, unique constraints), Docker | FastAPI tutorial; PostgreSQL tutorial; Docker getting-started | Move cases and the audit log from JSON into Postgres; expose a FastAPI endpoint to open a case | 3 weeks |
| 3. LLM foundations | Tokens, context window, temperature, embeddings, prompting, structured output (JSON), tool calling, cost and latency | Anthropic docs and its free courses on GitHub (anthropics/courses); Karpathy's "Intro to Large Language Models" talk | Wire LLMNavigator to the Claude API; compare it with KeywordNavigator on 20 products | 2 weeks |
| 4. Retrieval and documents | BM25, vector search and pgvector, hybrid search, reranking, vectorless tree search, OCR vs document VLMs, evaluation metrics (precision, recall, F1, top-k accuracy) | pgvector README; PageIndex repo; Hugging Face docs for document models | Experiment E2: keyword vs vector vs tree search on public CBP rulings, with a results table | 3 weeks |
| 5. Synthetic data and evaluation | Test oracles, ground truth, seeds, negative controls, train/validation/test splits, overfitting | The doc's "Synthetic test data" and "Evaluation plan" sections | Generator v1 (20 bundles), then 200 bundles plus a scoring script | 2 weeks |
| 6. Agents and tools | Agent loops, LangGraph graphs and state, MCP servers and clients, tool risk labels, prompt injection | LangGraph docs and tutorials; modelcontextprotocol.io; OWASP Top 10 for Agentic Applications | Mock MCP servers for TMS and broker; a LangGraph triage agent that calls them | 3 weeks |
| 7. Reliable workflows | Durable execution, retries, idempotency, outbox pattern, state machines | Temporal's free courses (learn.temporal.io); the doc's Data model section | Move workflow.py onto Temporal; crash-test it (Gate 3: zero duplicate writes) | 2 weeks |
| 8. Prompt optimisation | DSPy modules and signatures, metrics with feedback, GEPA | DSPy docs (GEPA page); the GEPA paper (arXiv 2507.19457) | Experiment E8: hand-written vs GEPA-tuned navigator prompt | 2 weeks |
| 9. Product surface | React and TypeScript basics, server-sent events, auth (OIDC) | React docs; FastAPI security docs | Approval inbox and evidence viewer web app | 3 weeks |
| 10. Production thinking | Kafka basics, Kubernetes basics, OpenTelemetry, policy engines (OPA), secrets, system design | "Designing Data-Intensive Applications" (Kleppmann); Kubernetes and OTel docs | Write a 2-page design review of the blueprint section: what you'd change, and why | 2 weeks, ongoing |
| Always | DSA and interview system design | LeetCode (curated lists), mock interviews | 1 to 1.5 hours daily, no exceptions | Ongoing |

## 4. Time estimate

| Milestone | What exists | Time from now (25 h/week) |
| --- | --- | --- |
| Show-able slice | Starter understood and extended, Postgres + FastAPI, Claude-powered navigator, first E2 numbers | 6 to 8 weeks |
| Research prototype (Phase 2) | Synthetic generator, E1/E2/E8 results, written report | 3 to 4 months |
| MVP (Phase 3) | Temporal workflow, mock MCP servers, approval web app, safety tests passing | 6 to 8 months |
| Design-partner pilot (Phase 4) | Real read-only data from a forwarder or broker | Depends on finding a partner; plan 9 to 12 months |
| Production (Phase 5) | Multi-tenant, real writes, security programme | A team effort, not a solo student project |

These were estimates at 25 hours a week, written before the full-time build plan. The project plan's gates are what count; track actual hours per step in PROGRESS.md and re-plan at each gate.

## 5. Which chat to use for what

Each place has its own guide in this project, with everything to paste. Open the guide and follow it.

| Where | Use it for | Guide (in this project) |
| --- | --- | --- |
| Claude Code on Ubuntu | All code, tests, setup, debugging; no explanations | `claude/chats/1_Claude_Code_build.md` |
| New chat "Mentor – M<NN>" (one per milestone) (in the project, or any chat outside it) | Learning what was built: concepts, why, alternatives, quizzes, interview drills | `claude/chats/2_Mentor_learning.md` |
| New chat "Design decisions – <topic>" (only when needed) | Architecture or scope changes, ADRs, updating the master doc | `claude/chats/3_Design_decisions.md` |
| Claude Doc (master design doc) | Source of truth for the design; updated through a Design decisions chat | — |
| The original research chat | Retired for daily use (very long, so every message is expensive) | — |

## 6. Prompt templates

- **Learn a concept:** "Teach me <concept> from zero using this project as the example. First explain it simply, then why we use it here, then 2 alternatives with trade-offs, then how it fails. End with 3 questions for me."
- **Before coding (Claude Code):** "Build <task>. Show a short plan (files, tests) first, then build without explanations, and add the PROGRESS.md entry at the end."
- **Review my code:** "Review my change in <file> like a senior engineer: correctness, edge cases, naming, tests missing. Don't rewrite it; list issues by importance."
- **Understand existing code (in a learning chat):** paste the file or function and ask "Explain this from zero: what it does, why it is designed this way, alternatives, how it can fail."
- **Trade-off drill:** "We chose <X> over <Y>. Argue for Y as strongly as you can, then tell me when Y would be the better choice."
- **Interview drill:** "Interview me on this project as a senior engineer at a top company: architecture, failure modes, scaling, AI evaluation. One question at a time; grade each answer."

## 7. Career and startup, realistically

- A project like this helps you stand out, especially with real numbers (E2/E8 results), clean code, tests and a clear write-up. But top offers are decided mainly in interviews: DSA, system design and how well you explain your own work. No project guarantees a package, so keep daily DSA practice.
- What makes the project count: a public (synthetic-data) GitHub repo, a README with a demo GIF, a short technical blog post on "vectorless tree search vs vector RAG for tariff classification", and the evaluation tables.
- For the startup later: the doc's Competitive landscape section is the starting point. Talk to 10 freight forwarders or customs brokers before building beyond the MVP; their answers matter more than more features. Before any real customer, check company-law, data-protection and customs-liability questions with professionals.

## 8. Weekly rhythm

- 5 days: about 3 h project (learning loop) + 1 to 1.5 h DSA.
- 1 day: review (update PROGRESS.md and notes; re-read one doc section; one interview drill).
- 1 day off.
