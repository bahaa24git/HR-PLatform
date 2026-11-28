-- Northstar intelligence layer: evaluation governance, AI tool actions,
-- workflow automation, document intake and workforce planning.
-- Additive only. Existing rows and IDs are preserved.

-- Formal evaluation workflow on top of the existing weighted KPI factors.
CREATE TABLE evaluations(
  id INTEGER PRIMARY KEY,
  employee_id INTEGER NOT NULL REFERENCES employees(id),
  period_id INTEGER NOT NULL REFERENCES performance_periods(id),
  evaluator_id INTEGER NOT NULL REFERENCES employees(id),
  version INTEGER NOT NULL DEFAULT 1 CHECK(version>=1),
  parent_id INTEGER REFERENCES evaluations(id),
  factors TEXT NOT NULL DEFAULT '[]',
  weighted_score REAL CHECK(weighted_score IS NULL OR weighted_score BETWEEN 0 AND 100),
  summary TEXT NOT NULL DEFAULT '',
  strengths TEXT NOT NULL DEFAULT '',
  development_areas TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'Draft' CHECK(status IN ('Draft','Submitted','Returned','Approved','Published','Under appeal','Under reevaluation','Superseded')),
  approver_id INTEGER REFERENCES employees(id),
  approved_at TEXT,
  published_by INTEGER REFERENCES employees(id),
  published_at TEXT,
  appeal_deadline TEXT,
  return_reason TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CHECK(evaluator_id!=employee_id),
  UNIQUE(employee_id,period_id,version)
);
CREATE INDEX evaluations_employee_period ON evaluations(employee_id,period_id,status);

CREATE TABLE evaluation_appeals(
  id INTEGER PRIMARY KEY,
  evaluation_id INTEGER NOT NULL REFERENCES evaluations(id),
  employee_id INTEGER NOT NULL REFERENCES employees(id),
  reason TEXT NOT NULL,
  reviewer_id INTEGER NOT NULL REFERENCES employees(id),
  status TEXT NOT NULL DEFAULT 'Submitted' CHECK(status IN ('Submitted','Upheld','Reevaluation ordered','Withdrawn')),
  decision TEXT NOT NULL DEFAULT '',
  decided_by INTEGER REFERENCES employees(id),
  decided_at TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CHECK(reviewer_id!=employee_id),
  UNIQUE(evaluation_id)
);

-- AI tool audit, proposed actions that need explicit human confirmation and usage metering.
CREATE TABLE ai_tool_calls(
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  conversation_id TEXT NOT NULL DEFAULT '',
  tool TEXT NOT NULL,
  arguments TEXT NOT NULL DEFAULT '{}',
  outcome TEXT NOT NULL CHECK(outcome IN ('ok','denied','invalid','error','proposed')),
  detail TEXT NOT NULL DEFAULT '',
  duration_ms INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX ai_tool_calls_user ON ai_tool_calls(user_id,id);

CREATE TABLE ai_actions(
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  source TEXT NOT NULL CHECK(source IN ('agent','automation','planner')),
  tool TEXT NOT NULL,
  arguments TEXT NOT NULL,
  summary TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'Proposed' CHECK(status IN ('Proposed','Executed','Rejected','Failed','Expired')),
  result TEXT NOT NULL DEFAULT '',
  conversation_id TEXT NOT NULL DEFAULT '',
  recommendation_id INTEGER,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  decided_at TEXT
);
CREATE INDEX ai_actions_user ON ai_actions(user_id,status);

CREATE TABLE ai_usage(
  id INTEGER PRIMARY KEY,
  user_id INTEGER REFERENCES users(id),
  purpose TEXT NOT NULL,
  provider TEXT NOT NULL DEFAULT '',
  model TEXT NOT NULL DEFAULT '',
  input_tokens INTEGER NOT NULL DEFAULT 0,
  output_tokens INTEGER NOT NULL DEFAULT 0,
  latency_ms INTEGER NOT NULL DEFAULT 0,
  outcome TEXT NOT NULL DEFAULT 'ok',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX ai_usage_user_time ON ai_usage(user_id,created_at);

-- Workflow automation: definitions, idempotent runs and human-facing recommendations.
CREATE TABLE automations(
  id INTEGER PRIMARY KEY,
  key TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  trigger TEXT NOT NULL CHECK(trigger IN ('schedule','event','schedule+event')),
  interval_minutes INTEGER NOT NULL DEFAULT 1440 CHECK(interval_minutes BETWEEN 5 AND 10080),
  enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
  ai_assisted INTEGER NOT NULL DEFAULT 0 CHECK(ai_assisted IN (0,1)),
  permitted_actions TEXT NOT NULL DEFAULT '[]',
  last_run_at TEXT,
  next_run_at TEXT
);

CREATE TABLE automation_runs(
  id INTEGER PRIMARY KEY,
  automation_id INTEGER NOT NULL REFERENCES automations(id),
  idempotency_key TEXT NOT NULL UNIQUE,
  trigger_ref TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL CHECK(status IN ('Running','Succeeded','Failed','Skipped')),
  attempts INTEGER NOT NULL DEFAULT 1,
  summary TEXT NOT NULL DEFAULT '',
  error TEXT NOT NULL DEFAULT '',
  started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  finished_at TEXT
);
CREATE INDEX automation_runs_status ON automation_runs(automation_id,status,id);

CREATE TABLE recommendations(
  id INTEGER PRIMARY KEY,
  automation_id INTEGER REFERENCES automations(id),
  kind TEXT NOT NULL,
  entity TEXT NOT NULL DEFAULT '',
  record_id INTEGER,
  recipient_id INTEGER NOT NULL REFERENCES employees(id),
  title TEXT NOT NULL,
  explanation TEXT NOT NULL,
  evidence TEXT NOT NULL DEFAULT '[]',
  suggested_actions TEXT NOT NULL DEFAULT '[]',
  method TEXT NOT NULL DEFAULT 'rule' CHECK(method IN ('rule','ai-assisted')),
  status TEXT NOT NULL DEFAULT 'Open' CHECK(status IN ('Open','Acknowledged','Actioned','Dismissed')),
  dedupe_key TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  decided_by INTEGER REFERENCES users(id)
);
CREATE INDEX recommendations_recipient ON recommendations(recipient_id,status);

-- Document intelligence. Extracted values are proposals until a human applies them.
CREATE TABLE document_categories(
  id INTEGER PRIMARY KEY,
  key TEXT NOT NULL UNIQUE,
  label TEXT NOT NULL,
  destination TEXT NOT NULL,
  keywords TEXT NOT NULL DEFAULT '[]',
  sensitive INTEGER NOT NULL DEFAULT 0 CHECK(sensitive IN (0,1)),
  active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
  builtin INTEGER NOT NULL DEFAULT 0 CHECK(builtin IN (0,1))
);

CREATE TABLE document_intake(
  id INTEGER PRIMARY KEY,
  uploaded_by INTEGER NOT NULL REFERENCES users(id),
  name TEXT NOT NULL,
  mime TEXT NOT NULL,
  size INTEGER NOT NULL CHECK(size>0),
  sha256 TEXT NOT NULL,
  storage_key TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'Uploaded' CHECK(status IN ('Uploaded','Needs review','Ready','Applied','Rejected','Failed')),
  doc_type TEXT NOT NULL DEFAULT 'unknown',
  confidence REAL NOT NULL DEFAULT 0 CHECK(confidence BETWEEN 0 AND 1),
  method TEXT NOT NULL DEFAULT 'rules',
  extraction_method TEXT NOT NULL DEFAULT '',
  extracted TEXT NOT NULL DEFAULT '{}',
  issues TEXT NOT NULL DEFAULT '[]',
  flags TEXT NOT NULL DEFAULT '[]',
  text_content TEXT NOT NULL DEFAULT '',
  duplicate_of INTEGER REFERENCES document_intake(id),
  applied_entity TEXT NOT NULL DEFAULT '',
  applied_record_id INTEGER,
  reviewed_by INTEGER REFERENCES users(id),
  reviewed_at TEXT,
  error TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX document_intake_sha ON document_intake(sha256);
CREATE INDEX document_intake_owner ON document_intake(uploaded_by,status);

CREATE TABLE vendor_bills(
  id INTEGER PRIMARY KEY,
  vendor_name TEXT NOT NULL,
  vendor_key TEXT NOT NULL,
  number TEXT NOT NULL,
  issued TEXT NOT NULL,
  due TEXT,
  currency TEXT NOT NULL CHECK(length(currency)=3),
  subtotal_cents INTEGER CHECK(subtotal_cents IS NULL OR subtotal_cents>=0),
  tax_cents INTEGER NOT NULL DEFAULT 0 CHECK(tax_cents>=0),
  total_cents INTEGER NOT NULL CHECK(total_cents>0),
  project_id INTEGER REFERENCES projects(id),
  status TEXT NOT NULL DEFAULT 'Draft' CHECK(status IN ('Draft','Approved','Cancelled')),
  intake_id INTEGER REFERENCES document_intake(id),
  created_by INTEGER NOT NULL REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(vendor_key,number)
);

CREATE TABLE expense_claims(
  id INTEGER PRIMARY KEY,
  employee_id INTEGER NOT NULL REFERENCES employees(id),
  merchant TEXT NOT NULL,
  day TEXT NOT NULL,
  amount_cents INTEGER NOT NULL CHECK(amount_cents>0),
  currency TEXT NOT NULL CHECK(length(currency)=3),
  category TEXT NOT NULL,
  project_id INTEGER REFERENCES projects(id),
  description TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'Submitted' CHECK(status IN ('Submitted','Approved','Rejected')),
  intake_id INTEGER REFERENCES document_intake(id),
  reviewer_id INTEGER REFERENCES employees(id),
  decision_reason TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX expense_claims_employee ON expense_claims(employee_id,status);

CREATE TABLE bank_transactions(
  id INTEGER PRIMARY KEY,
  day TEXT NOT NULL,
  description TEXT NOT NULL,
  amount_cents INTEGER NOT NULL CHECK(amount_cents>0),
  direction TEXT NOT NULL CHECK(direction IN ('credit','debit')),
  currency TEXT NOT NULL CHECK(length(currency)=3),
  reference TEXT NOT NULL DEFAULT '',
  fingerprint TEXT NOT NULL UNIQUE,
  intake_id INTEGER REFERENCES document_intake(id),
  matched_payment_id INTEGER REFERENCES payments(id),
  created_by INTEGER NOT NULL REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Workforce development and planning.
CREATE TABLE development_plans(
  id INTEGER PRIMARY KEY,
  employee_id INTEGER NOT NULL REFERENCES employees(id),
  skill TEXT NOT NULL,
  evidence TEXT NOT NULL DEFAULT '[]',
  current_proficiency REAL CHECK(current_proficiency IS NULL OR current_proficiency BETWEEN 0 AND 100),
  target_proficiency REAL NOT NULL CHECK(target_proficiency BETWEEN 0 AND 100),
  learning_activity TEXT NOT NULL DEFAULT '',
  course_id INTEGER REFERENCES courses(id),
  practical_assignment TEXT NOT NULL DEFAULT '',
  mentor_id INTEGER REFERENCES employees(id),
  start TEXT NOT NULL,
  end TEXT NOT NULL,
  success_criteria TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'Draft' CHECK(status IN ('Draft','Pending approval','Approved','Rejected','Completed')),
  origin TEXT NOT NULL DEFAULT 'manual' CHECK(origin IN ('manual','recommended','ai-assisted')),
  created_by INTEGER NOT NULL REFERENCES users(id),
  approved_by INTEGER REFERENCES users(id),
  approved_at TEXT,
  decision_reason TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  CHECK(end>=start),
  CHECK(mentor_id IS NULL OR mentor_id!=employee_id)
);
CREATE INDEX development_plans_employee ON development_plans(employee_id,status);

ALTER TABLE tasks ADD COLUMN required_skills TEXT NOT NULL DEFAULT '[]';

-- Missing indexes on frequently scoped relationships.
CREATE INDEX IF NOT EXISTS idx_tasks_project ON tasks(project_id);
CREATE INDEX IF NOT EXISTS idx_kpis_employee_period ON kpis(employee_id,period_id);
CREATE INDEX IF NOT EXISTS idx_project_members_project ON project_members(project_id,employee_id);
CREATE INDEX IF NOT EXISTS idx_project_members_employee ON project_members(employee_id);
CREATE INDEX IF NOT EXISTS idx_leads_owner ON leads(owner_id);
CREATE INDEX IF NOT EXISTS idx_deals_owner ON deals(owner_id);
CREATE INDEX IF NOT EXISTS idx_activities_owner ON activities(owner_id,status);
CREATE INDEX IF NOT EXISTS idx_notifications_employee ON notifications(employee_id,id);
CREATE INDEX IF NOT EXISTS idx_invoices_contract ON invoices(contract_id);
CREATE INDEX IF NOT EXISTS idx_time_records_task ON time_records(task_id);
CREATE INDEX IF NOT EXISTS idx_deliverables_project ON deliverables(project_id);
CREATE INDEX IF NOT EXISTS idx_employees_team ON employees(team_id);
CREATE INDEX IF NOT EXISTS idx_employees_department ON employees(department_id);

INSERT OR IGNORE INTO settings(key,value) VALUES('appeal_window_days','14');

INSERT INTO schema_versions(version) VALUES(15);
