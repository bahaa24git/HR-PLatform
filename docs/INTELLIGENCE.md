# Northstar intelligence layer

Technical reference for the AI agent, workflow automation, document intelligence,
skills & workload planner, evaluation governance and role dashboards added in
schema version 15. Everything runs inside the existing Python/SQLite modular
monolith; there is no second application, no build step and no new runtime
dependency.

## Module map

| Module | Responsibility |
| --- | --- |
| `backend/evaluations.py` | Formal evaluation workflow on top of the existing weighted KPI factors: draft → submit → independent approval → publication → appeal → reevaluation. Shared `weighted_score()` formula. |
| `backend/ai.py` | Existing advisor, extended into the agent: page context, bounded tool-calling loop, fact/calculation/prediction separation, usage metering, rate limiting, `structured_call()` helper. |
| `backend/ai_tools.py` | Tool registry with JSON schemas, server-side validation, read tools over scoped services, proposal-only write tools, confirmation/execution, injection flagging, tool audit log. |
| `backend/automation.py` | Automation engine (definitions, idempotent runs, retries, savepoint isolation, event hook with loop guard, scheduler thread) and the rule handlers. |
| `backend/documents.py` | Shared document pipeline for classification and extraction, review/correction, authorized apply, expense claims, vendor bills, bank transactions, custom categories. |
| `backend/planner.py` | Skill profiles, evidence-based gaps, development-plan recommendation and approval, workload/capacity, allocation recommendation and apply, capacity forecast, skills matrix, department shortages. |
| `backend/dashboards.py` | Role dashboards composed from the services above plus existing analytics; finance and department metric builders reused by AI tools. |
| `backend/telemetry.py` | In-process error-class counters for the System Administrator dashboard. |
| `frontend/intelligence-ui.js`, `frontend/intelligence.css` | Dashboards, Ask AI, Evaluations, Skills & workload, Documents, Automations, Recommendations. |

### New API endpoints

```
GET  /api/dashboards/role?start&end
GET  /api/ai/tools                     POST /api/ai/tools/<tool>        (direct read tools, no model)
GET  /api/ai/actions                   POST /api/ai/actions/<id>         {decision: confirm|reject, confirmed}
POST /api/ai                           (existing; now accepts context {page, entity, record_id})
GET/POST  /api/evaluations             GET/PATCH /api/evaluations/<id>
POST /api/evaluations/<id>/{submit|review|publish|appeal}
POST /api/evaluations/appeals/<id>/decision
GET  /api/evaluations/overview
GET  /api/planner/{workload|capacity|matrix|shortages|profile|suggest-plan}
POST /api/planner/{allocation|allocation-apply}
GET/POST /api/planner/plans            POST /api/planner/plans/<id>      {action: submit|approve|reject|complete}
GET  /api/automations                  PATCH /api/automations/<id>       POST /api/automations/<id>/run
POST /api/automations/runs/<id>/retry
GET  /api/recommendations?status       POST /api/recommendations/<id>    {action: acknowledge|dismiss|propose}
GET/POST /api/intake                   GET/PATCH /api/intake/<id>        GET /api/intake/<id>/file
POST /api/intake/<id>/{apply|reject|ai-assist}
GET/POST /api/document-categories      GET /api/expense-claims           POST /api/expense-claims/<id>/decision
GET  /api/vendor-bills                 POST /api/vendor-bills/<id>       GET /api/bank-transactions
```

### Schema (migration `015_intelligence.sql`, additive)

`evaluations`, `evaluation_appeals`, `ai_tool_calls`, `ai_actions`, `ai_usage`,
`automations`, `automation_runs`, `recommendations`, `document_categories`,
`document_intake`, `vendor_bills`, `expense_claims`, `bank_transactions`,
`development_plans`; `tasks.required_skills`; 13 missing relationship indexes;
setting `appeal_window_days` (14). The initializer backs the database up to
`data/backups/<name>-before-v15.sqlite3` before applying it. Existing rows and IDs
are untouched.

## Evaluation governance

| Rule | Enforcement |
| --- | --- |
| Team leaders evaluate assigned employees only | `create/submit_evaluation` require `assigned_leader()`; it now also excludes the leader's own line manager, the team's manager and owner/HR/manager/executive/admin accounts. |
| No self-evaluation | `CHECK(evaluator_id!=employee_id)`; employees can only set `status='Review requested'` on their own KPIs, never `actual`/`target`/`weight`. |
| Configurable weights per department/position | Existing `kpi_templates` (position + seniority) and per-employee KPIs. |
| Approved weighted calculation | `evaluations.weighted_score()` — Σ min(1, achievement)·weight / Σ weight; achievement = actual/target (higher-is-better) or target/actual (lower-is-better). Now also used by the HR dashboard and performance insights (they previously had two slightly different copies). |
| Independent approval before publication | `can_review()`: HR, or a manager supervising the employee, never the employee or evaluator; explicit confirmation required. |
| Employees see published only | `visible()` filters by status and `published_at`. |
| Appeals | Once per version, within `appeal_window_days`; reviewer chosen automatically and never the employee, evaluator, approver or publisher where an alternative exists. |
| Reevaluation preserves original | Decision "Reevaluation ordered" sets the original to *Under reevaluation* (factors/score unchanged) and creates version n+1; publishing it marks the original *Superseded*. |
| Factors locked during review | KPI target/weight/actual edits return 409 while an evaluation is Submitted/Approved/Published/Under appeal. |
| Auditable | Every transition writes `audit_logs` (entity `evaluations`). |
| AI cannot modify | No evaluation, appeal, payroll, hiring or termination function is a tool; `FORBIDDEN_TOOLS` is denied and logged. Automations only send reminders. |

## AI agent

### Flow

1. Existing checks run first (admin denial, peer-salary denial, permission-scoped evidence).
2. Configuration and per-user rate limit (15 requests/minute, from `ai_usage`).
3. `agent_context` = `get_my_context` + validated page/record context (the record is
   described only if the user can read it).
4. Provider round with a strict JSON schema. If the model returns `tool_calls`,
   the server validates and executes them (≤6 per round, ≤12 total, ≤4 rounds) and
   sends `tool_results` back as data. Otherwise the answer is final.
5. The answer separates `facts`, `calculations`, `predictions` and
   `recommendations`, lists `sources`, a `confidence` level and follow-up questions.
6. History, report snapshots, PDF export and permission re-validation work as before.

Tool calling is provider-agnostic: it uses the schema-constrained JSON output that
both supported providers (OpenAI Responses-compatible and Gemini) already handle,
rather than vendor-specific function-calling formats.

### Tools

Read: `get_my_context`, `get_tasks`, `get_upcoming_deadlines`, `get_project_status`,
`get_workload_distribution`, `get_employee_skills`, `get_skill_gaps`,
`get_capacity_forecast`, `get_performance`, `get_evaluation_status`,
`get_pending_approvals`, `get_crm_pipeline`, `get_stale_leads`, `get_sales_summary`,
`get_financial_summary`, `get_department_metrics`, `search_records`, `get_recommendations`.

Write (proposal only): `create_task`, `reassign_task`, `update_task_priority`,
`schedule_meeting`, `create_follow_up`, `draft_development_plan`.

Report drafting uses the existing structured report schema in the final answer
(no tool is needed).

### Safeguards

* Every tool has an explicit schema; unknown, missing or mistyped arguments are rejected.
* Read tools call the same scoped services as the UI; there is no SQL tool.
* Role availability is checked per tool (for example `get_financial_summary` only for owner/accountant; nothing for system administrators).
* Write tools are dry-run inside a rolled-back savepoint, then stored as a proposal. Only the same user can confirm, within 24 hours, with `confirmed: true`. Execution re-runs the normal service (all business rules and permissions). Failures roll back and are recorded.
* Retrieved strings are length-bounded, control characters removed, and instruction-like text is flagged with a warning; the instructions tell the model such text is data.
* Every tool call is logged in `ai_tool_calls` (ok / denied / invalid / error / proposed) and every provider request in `ai_usage` (tokens, latency, outcome).

### Without a configured model

Ask AI shows that AI is unavailable (no simulated answers, unchanged policy), but
the **Quick data** panel still works: it calls read tools directly and renders the
structured result with no model involved.

## Workflow automation

| Automation | Trigger | Output |
| --- | --- | --- |
| Project deadline risk | Hourly + task change event | Recommendation to the project manager with signals (overdue/blocked tasks, dependency waits, overdue milestones, open high risks, assignee capacity after approved leave, remaining hours vs working days), contributing tasks and suggested actions (reassign to the least-loaded qualified member, raise priority, request blocker information, review meeting). |
| Evaluation readiness | Daily | Reminders to leaders (evaluation due, missing factors, missing results), reviewers (approval pending > 3 days), employees (appeal window closing) and HR (employees without an evaluator, appeals pending > 7 days). |
| CRM follow-up | Daily | Recommendation to the lead owner with reason, suggested next working-day slot and a draft message; can be turned into a planned activity after confirmation. Nothing is sent externally. |
| Overdue invoices | Daily | Alert to accountants (or owners if none). |

Engine guarantees: idempotency key per trigger slot (`automation_runs.idempotency_key` UNIQUE);
duplicate recommendations prevented by `dedupe_key` (week + evidence signature);
notifications de-duplicated through `notification_keys`; each run inside a savepoint so a
failure leaves no partial writes; failed runs retry up to 3 attempts (manual retry
for admin/owner); event triggers ignored while an automation runs (loop guard);
run summaries contain counts only and errors only an error class.

The scheduler is a daemon thread started by `python -m backend.server` (disable with
`--no-scheduler` or `NORTHSTAR_SCHEDULER=0`). It runs each due automation in its own
`BEGIN IMMEDIATE` transaction every 60 seconds.

AI is deliberately not used inside automations: network calls would hold the SQLite
write lock and outcomes must be reproducible. AI assistance is available on demand
(document assist, Ask AI on a recommendation's records).

## Document intelligence

One pipeline serves both classification and processing:

1. **Validation** – extension allow-list (PDF, DOCX, TXT, CSV, PNG, JPG), 5 MB limit, magic-byte signature check, binary check for text files; stored privately under a random name in the database-local `intake` folder; SHA-256 recorded.
2. **Text** – PDF text layer (pypdf), DOCX XML, TXT/CSV with encoding fallback; OCR through the Tesseract CLI (and `pdftoppm` for scanned PDFs) when installed, otherwise an explicit "enter values manually" issue.
3. **Classification** – keyword scoring over active categories (built-in + custom) with structural signals (CV contact/degree/date ranges, invoice number + total, issuer vs bill-to for customer vs vendor invoices). Confidence is reported; below 0.7 the document needs review. Sensitive categories (CV, HR documents) always need review.
4. **Extraction** – invoices (number, dates, currency, subtotal, tax, total, bill-to, issuer, line items), receipts (merchant, date, amount, currency, suggested category), bank statements (CSV column mapping incl. debit/credit, or text lines), CVs (name, email, phone, links, skills from the company vocabulary, education, experience, certifications — never age, gender, nationality, religion, marital status or photos), contracts/briefs/reports (title, dates, matching client, labelled amount). Each field carries a confidence and its source.
5. **Validation** – required fields, subtotal + tax = total, line arithmetic, due ≥ issue date, future receipt dates, duplicate file, duplicate invoice number / vendor bill, already-imported bank rows, existing candidate email.
6. **Review** – the user can change the type, correct any field (recorded as confidence 1.0, audited) and optionally ask the configured model for unverified suggestions (capped at 0.9 confidence; accepted field by field).
7. **Apply** – only with explicit confirmation and no blocking issues: customer invoice → **Draft** invoice on an approved contract in the same currency (finance roles via the existing invoice service); vendor invoice → Draft vendor bill (finance; different approver); receipt → submitted expense claim (finance approves; no self-approval); bank statement → deduplicated bank transactions (finance; reconciliation stays manual); CV → candidate on a vacancy in the user's recruitment scope, CV attached, no ranking; HR document → private employee document (HR); contract/brief/report/purchase document → attachment on a client contract or project the user can read and write, with duplicate prevention.

Document visibility: the uploader; finance roles for finance types; HR for CV/HR types.
System administrators cannot upload or view business documents. Instruction-like text
inside a document is flagged, forces review, and cannot trigger anything.

## Skills & workload planner

* **Skill levels** come from `employee_skills` assessments; profile skills are shown as "declared, not assessed".
* **Gaps** require evidence: a position requirement without an adequate assessment (shown as *unknown — assessment needed* when unassessed), a development area named in a published evaluation, a career-path requirement, or an approved development goal. Upcoming task demand only strengthens an existing gap; it never creates one.
* **Development plan recommendation** – skill, evidence, current/target proficiency, matching active course, a supervised practical assignment from upcoming suitable work, a mentor (assessed ≥ 80, same department preferred), period and measurable criteria. Proposed by HR, the assigned leader or the department manager; approved by HR or the department manager (never the employee). Approval creates the learning plan so progress flows into existing training tracking. Employees see only approved plans.
* **Workload** – demand = remaining estimated hours of open tasks due in the horizon (overdue included) plus a pro-rated share of later tasks; capacity = scheduled working days − approved full-day leave × configured daily hours. Pending leave is shown, not deducted. Leave is never a performance signal.
* **Allocation** – for a project, PM/supervisor describes work items; each unit is scored on recorded skill fit (55%), remaining capacity (30%), role specialization (15%), with a penalty for stacking complex work on one person and a small bonus for approved development goals on low-complexity work. Units that nobody can take within capacity before the due date are listed as unassigned. Apply creates tasks through the standard task service in one transaction.
* **Capacity forecast** – confirmed demand from assigned tasks; approved-contract projects' unplanned hours; approved contracts without a project (hours unknown); open pipeline shown as value × probability only, never as staffed hours. Warnings list options (redistribute, reschedule, train, temporary support, staffing review) and never initiate hiring.

## Role dashboards

| Role | View |
| --- | --- |
| Owner, Executive | Agency overview (finance KPIs for owner only) |
| HR | People overview |
| Department manager | Department overview |
| Team leader | Team overview |
| Employee | My workspace |
| Sales manager, Sales leader | Sales overview (team-scoped for leaders) |
| Sales | My sales |
| Project manager | Delivery overview |
| Accountant | Finance overview |
| System administrator | System health |

Date range presets and custom ranges compare against the preceding period of equal
length. Point-in-time metrics are labelled "current". Rows drill down to the record
(or page) when the user can open it. Recommendations show their source, method and
update time. No sample values are used; empty states explain what data is missing.
Where records cannot support a requested metric (for example tasks have no completion
timestamp, so "on-time delivery" cannot be measured), a supported proxy is shown with
its exact definition ("Open work on schedule", "First-time approval").

## External AI provider and data transfer

* **Providers:** any OpenAI Responses-compatible endpoint, or Google Gemini (`AI_PROVIDER=auto|openai|gemini`). Remote endpoints must use HTTPS; loopback HTTP is allowed, so a local model server (for example a Responses-compatible local inference server) can be used to keep data on the machine.
* **Data sent per Ask AI request:** the question, up to 8 prior messages of the same conversation, the user's role/department/team context, permission-scoped evidence (existing behaviour: up to 100 records per authorized entity), the tool catalogue and tool results the model requested. Peer salaries, anonymous identities and raw survey responses are excluded. Document assist sends up to 12,000 characters of the selected document.
* **Retention:** OpenAI requests set `store: false`. Provider-side retention for abuse monitoring is governed by the provider account's terms and must be reviewed by the company; Northstar stores answers, tool logs and usage locally.
* **Configuration:** `AI_API_KEY`, `AI_MODEL`, optional `AI_PROVIDER`, `AI_BASE_URL` in `.env` (never sent to the browser). Token usage and latency are visible on the System Administrator dashboard.

## Setup changes

* No new Python or Node dependency. Optional OCR: install the Tesseract CLI (and Poppler's `pdftoppm` for scanned PDFs) on the server's PATH.
* Start the server as before. The automation scheduler starts automatically; add `--no-scheduler` for maintenance runs.
* Migration 15 applies automatically on start, after a backup.

## Security review summary

| Area | Status |
| --- | --- |
| Authentication | Unchanged session model (hashed tokens, HttpOnly/SameSite cookies, login throttling). All new endpoints require a session. |
| Authorization | Every new endpoint checks role and record scope on the server; UI visibility is not relied upon. System administrators get only technical status (automation health, no business records). |
| Record-level access | Reuses `scope_ids`, `business.records/record/writable`, `list_resource`, `project_ids`. Documents, recommendations and proposals are owner-bound. |
| AI | No unrestricted DB access, schema-validated arguments, proposal + explicit confirmation for writes, forbidden-tool list, injection flagging, tool and usage logs, rate limit, provider errors never echoed. |
| Uploads | Allow-list, signatures, size limit, private random storage, authorized download, SHA-256 duplicate detection. No malware scanning (unchanged limitation). |
| Transactions | Mutations run in `BEGIN IMMEDIATE`; AI requests (chat and document assist) do not hold the write lock during network calls; dry runs and automation runs use savepoints. |
| Audit | Evaluation transitions, plan decisions, document corrections/applies, expense/bill decisions, AI proposal decisions and automation administration are audited. |
| XSS / CSP | All dynamic HTML is escaped; no inline scripts or inline styles (CSP unchanged). |

## Remaining limitations and technical debt

1. **Live AI not verified here.** No provider credentials were available; the agent loop, tool execution, proposals, usage metering and error paths are covered by tests with a mocked provider only.
2. **Client portal not implemented.** Accounts are tied to employee records; a separately authenticated client identity model is required before exposing projects to clients. Building it safely is a separate project.
3. **Agent evidence volume.** The pre-existing evidence pre-load (up to 100 records per entity) is kept for compatibility; tools now allow more targeted retrieval and the pre-load could be reduced later for stricter data minimisation.
4. **Rule-based intelligence.** Risk, staleness, classification and extraction are transparent heuristics, not trained models. Confidence values are heuristic scores, not calibrated probabilities.
5. **OCR is optional** and depends on server tools; without them scanned documents require manual entry.
6. **Bank reconciliation** is not implemented: transactions are imported and deduplicated; matching to receipts remains manual.
7. **Vendor bills and expense claims** are operational records, not an accounting ledger (no payment of bills, no tax engine).
8. **Task completion dates** are not stored, so time-based on-time delivery cannot be calculated.
9. **Arabic translations** for the new screens are not yet added; labels fall back to English (RTL layout still applies).
10. **Scheduler** runs in the web process; multiple server processes would each run it (idempotency keys prevent duplicate work, but a single scheduler process is recommended in production).
11. **Browser suite:** two pre-existing failures (also failing on the previous commit): `department deliverable review connects project effort to employee evidence` and `projects and campaigns support creation…` (risk owner must be a project member). They are test-fixture/ordering issues in the existing suite and were not changed.
