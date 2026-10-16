# Learning and Build Plan: from beginner to owning this project

Written 14 Oct 2026 for Chetan (7th semester, new to AI engineering). Assumes about 25 hours a week. With 15 hours a week, multiply every duration by about 1.6.

## 0. Current focus: 20-day resume sprint (about 19 Oct to 7 Nov 2026)

Goal: one narrow, finished, measured project that is strong in interviews. After the sprint, continue with the stages below to reach industry level.

| Days | Work | Done when |
| --- | --- | --- |
| 1-3 | Ubuntu, git, Python, uv, Docker, Claude Code; starter in a private GitHub repo | 31 tests pass locally; CLAUDE.md and PROGRESS.md committed |
| 4-7 | Understand every starter module; add 5-10 tests yourself | Can explain the MSCU8849201 case and each module without notes |
| 8-12 | LLM basics; connect LLMNavigator to the Claude API; collect 50-100 product descriptions with known HTS codes from public CBP rulings (CROSS) | Labelled test set saved; LLM navigator runs on it |
| 13-15 | Experiment E2: keyword vs vector (pgvector or a simple embedding baseline) vs tree search | Results table: top-1 and top-3 accuracy at 6 and 10 digits, tokens and seconds per query |
| 16-18 | Postgres + FastAPI: store cases and audit; endpoint to open and view a case; docker compose | `docker compose up` gives a working demo |
| 19-20 | README with demo GIF and results; short blog post on E2; interview drill | Repo public (synthetic and public data only); you can defend every choice |

Rules for the sprint: no new scope (no Temporal, MCP, web app or GEPA yet); report only measured numbers; describe it honestly as a prototype on synthetic and public data; DSA practice daily alongside.

## 0. Current focus: 20-day resume sprint (19 Oct to 7 Nov 2026)

The daily plan is in `claude/20_Day_Sprint_Plan.md`. It replaces an earlier, narrower sprint table that was here. During the sprint, Claude Code builds and you run the learning loop below on each day's work. After the sprint, continue with the stages in section 3 to reach industry level.

## 1. The method: learn by building, one component at a time

Use the same five-step loop for every component of the project:

1. **Read** the section of the design doc that covers the component.
2. **Learn the concept** in the Mentor chat, from zero, using this project as the example (prompt templates in section 6).
3. **Build it yourself** in Ubuntu with Claude Code acting as a reviewer. Type the core logic yourself the first time; let Claude Code write boilerplate, tests and setup.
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

### Claude Code habits that save tokens and teach you more
- `CLAUDE.md` in the repo is read automatically each session. Keep it short (rules plus where things are). It already exists; add one line: "The user is learning. Explain the plan before coding, keep diffs small, and ask the user to write the core logic first."
- Use **plan mode** before any change: Claude proposes and you approve. Read every plan.
- Run one task per session, and use `/clear` between unrelated tasks. Point Claude to files instead of pasting their contents.
- Create a custom command `.claude/commands/teach.md` containing: "Explain $ARGUMENTS in this repo from zero: what it does, why it is designed this way, alternatives, how it can fail. Then ask me 3 questions."
- Commit after every working step. Git history is your learning log.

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

These are estimates for a beginner learning while building. They will move. Track actual hours in PROGRESS.md and re-plan monthly.

## 5. Which chat to use for what

| Where | Use it for | Do not use it for |
| --- | --- | --- |
| This research chat | Already done (research, design doc). Use only for big design changes | Daily learning (too long, expensive) |
| New chat: "Mentor – <topic>" (one per stage) | Learning concepts, quizzes, "why this, not that" | Writing project code |
| New chat: "Design decisions" | Changing architecture, new ADRs, reviewing trade-offs | Tutorials |
| Claude Code on Ubuntu | All implementation, tests, debugging, refactoring | Long theory lessons |
| Claude Doc (master doc) | The source of truth; update it when a decision changes | Notes and scratch |

Start each new chat with: "Read claude/00_START_HERE_project_context.md. Today's topic: <topic>. My level: <beginner/intermediate>."

## 6. Prompt templates

- **Learn a concept:** "Teach me <concept> from zero using this project as the example. First explain it simply, then why we use it here, then 2 alternatives with trade-offs, then how it fails. End with 3 questions for me."
- **Before coding (Claude Code):** "I want to build <task>. Don't write code yet. Explain the plan, the files you'd touch and the tests you'd add. I'll write <core function> myself."
- **Review my code:** "Review my change in <file> like a senior engineer: correctness, edge cases, naming, tests missing. Don't rewrite it; list issues by importance."
- **Understand existing code:** "/teach freight_exceptions/settlement.py"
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
