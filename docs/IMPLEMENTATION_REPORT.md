# Intelligence layer — implementation report

Date: 24 November 2026 · Branch: `dark-ui` · Starting revision: `5c1f3b8` · Schema: v14 → v15.
Technical details, security review and limitations: [INTELLIGENCE.md](INTELLIGENCE.md).

## 1. What already existed

| Area | Found | Gap against the specification |
| --- | --- | --- |
| AI advisor | Real-provider advisor (OpenAI Responses / Gemini), permission-scoped evidence pre-load, intent routing, structured reports, PDF export, per-user history, salary/admin denials. | No tools, no context awareness beyond the role, no actions, no fact/prediction separation, no usage/cost tracking or rate limit. |
| Workflows | Leave approval chains, payroll guards, deliverable review, lifecycle workflows, in-app reminders. | No automation engine, triggers, retries, run logs or recommendations. |
| Documents | Private HR/business uploads; CV text extraction with keyword skill matching. | No classification, invoice/receipt/bank extraction, review screen or routing. |
| Performance | Weighted KPIs per employee and period, KPI templates per position/seniority, leader-only KPI edits, discussions. | No submit → independent approval → publication → appeal → reevaluation workflow; the leader created *and* approved factors; employees could not request a review (blocked) and the edit path would have let them change their own results. |
| Skills/workload | Skill assessments, career paths with advisory gaps, learning plans, a weekly backlog vs reference capacity figure. | No evidence-based gap analysis, development-plan approval, leave-aware capacity, allocation recommendation or forecast. |
| Dashboards | One HR-style dashboard and one commercial dashboard. | Not role-specific; no date ranges/comparisons, finance, project, sales-employee or system views. |
| Client portal | Not implemented (documented boundary). | Still not implemented — see limitations. |

## 2. What was implemented

* **AI agent (extended, not duplicated):** same `/api/ai` endpoint, history and report pipeline; 18 scoped read tools and 6 proposal-only write tools with JSON schemas; bounded multi-round tool loop; page/record context; facts / calculations / predictions / recommendations / sources / confidence; proposals with confirmation dialog; usage metering and per-user rate limit; direct "Quick data" lookups that work without a model; redesigned Ask AI page with role-specific suggested questions.
* **Workflow automation:** engine with schedule + event triggers, idempotent runs, savepoint isolation, retries, loop guard, background scheduler, execution log; four automations (project deadline risk, evaluation readiness, CRM follow-up, overdue invoices); recommendations inbox where suggested actions become confirmed proposals; Automations admin page.
* **Document processing & classification:** one shared pipeline; invoices, receipts, bank statements (CSV/text), CVs, contracts, briefs, reports, purchase and HR documents; custom categories; confidence per field; arithmetic/duplicate validation; correction, optional AI assist, reject, and authorized apply to draft invoices, vendor bills, expense claims, bank transactions, candidates, employee documents or record attachments.
* **Skill development & workload planner:** skill profiles, evidence-based gaps, recommended development plans with HR/manager approval (feeding learning plans), leave-aware workload, fair allocation recommendation with apply, capacity forecast separating confirmed and speculative demand, skills matrix, department shortages.
* **Evaluation governance:** evaluations and appeals as described in INTELLIGENCE.md, with factor locking and full audit.
* **Role dashboards:** ten views (agency, HR, department, team, employee, sales manager, sales, project, finance, system) with KPIs, trend comparison, charts, tables, drill-down, empty states, recommendations, quick actions and date ranges; responsive to phone width.

## 3. What was fixed in existing logic

| Defect | Fix |
| --- | --- |
| A team leader could set KPIs for, evaluate or plan the development of their own department manager when the manager was recorded in the leader's team (present in the demo company). | `assigned_leader()` now excludes the leader's line manager, the team manager and owner/HR/manager/executive/admin accounts. |
| Employees could not request a review of their own KPI (blocked by the leader-only check), while the general edit path allowed self-reported `actual` values. | The evaluated employee may only set `Review requested`; results, targets and weights remain leader-only. |
| Two different weighted-score formulas (dashboard rounded to integer and ignored `Completed`; insights did not). | Single `weighted_score()` used by dashboard, insights and evaluations. |
| Empty optional list fields were stored as `''` (invalid JSON). | Stored as `'[]'`. |
| Long AI document calls would have held the SQLite write lock. | `/ai-assist` requests, like `/api/ai`, skip the immediate transaction. |
| Unhandled server errors were only printed. | Error classes are counted for the System Administrator dashboard (no messages or payloads). |
| Missing indexes on frequently scoped relationships. | 13 indexes added in migration 15. |
| `test_leave_approval_balance_history_and_replay` failed between late November and year-end (leave dated today+40 days falls in next year's balance). | Test now checks the balance of the leave's own year; product behaviour (per-year balances) was correct. |

## 4. Tests

| Suite | Command | Result |
| --- | --- | --- |
| Unit/integration (existing 132 + new 32) | `python -m unittest discover -s tests -p "test_*.py"` | **164 passed, 2 skipped** (skips pre-existing, environment-dependent). |
| New intelligence tests | `tests/test_intelligence.py` | 32 passed: evaluation lifecycle, visibility, self-evaluation and hierarchy denial, factor lock, return/resubmit, independent appeal and preserved reevaluation; forbidden AI tools, argument validation, role availability, proposal-only writes with owner confirmation, injection flagging, agent tool loop with mocked provider, rate limit; automation idempotency, failure rollback and retry, event trigger and loop guard, recommendation → proposal → execution, reminders never score; invoice extraction/arithmetic/duplicates, authorized draft creation, unknown and partial documents, reclassification, malicious text, file validation and access, expense approval separation, bank CSV deduplication, CV sensitive-field exclusion; leave-aware capacity, unknown vs documented gaps, plan approval, allocation within skills/capacity and transactional apply, speculative pipeline; every role dashboard, dashboard privacy, finance reconciliation with SQL. |
| Browser (Playwright, Chrome) | `python scripts/run_browser_tests.py` | **40 passed, 2 failed.** Both failures (`department deliverable review…`, `projects and campaigns support creation…`) also fail on the unmodified starting revision (verified in a separate worktree); they are pre-existing fixture/ordering issues. One regression found by this suite (advisor history tables) was fixed. |
| Role UI walk-through (manual script, Chrome) | 9 demo roles × every permitted new page, plus phone width | No failed requests or script errors; no horizontal overflow at 390 px. |
| Migration preservation | `python scripts/verify_migration.py` | Passed through v15. |
| Working database upgrade (temporary copy, source read-only) | `python scripts/verify_working_copy.py` | Passed: 16 business tables preserved; integrity and foreign keys clean. |
| Packaged smoke | `python scripts/smoke_install.py` | Passed. |
| Frontend syntax | `npm run check` | Passed (includes the new module). |

Not tested: a live AI provider (no credentials available), OCR (Tesseract not installed on the test machine), Arabic rendering of the new screens.

## 5. Integrations verified

CRM → follow-up automation → planned activity · Sales contract → project → planner allocation → tasks · Tasks → workload/capacity → deadline-risk recommendations → reassignment proposal · Tasks/KPIs → evaluations → published results → skill gaps → development plan → learning plan · Approved leave → capacity (never performance) · Documents → draft invoices / vendor bills / expense claims / bank records / candidates / record attachments · Finance records → finance dashboard and AI finance summary (reconciled with SQL) · AI agent → all of the above through scoped tools only.

## 6. What remains incomplete

Client portal; live-provider acceptance; calibrated (trained) models instead of rules; bank reconciliation; payment of vendor bills / accounting ledger; task completion timestamps for on-time delivery; Arabic strings for new screens; reducing the legacy agent evidence pre-load; the two pre-existing browser-test failures. See INTELLIGENCE.md § Remaining limitations.
