-- FixFlow AI database tables. Runs once when the PostgreSQL container is first created.
CREATE EXTENSION IF NOT EXISTS vector;

-- Condo units (seeded: one mock condo, about 200 units, e.g. 'A-12-03')
CREATE TABLE units (
    id          SERIAL PRIMARY KEY,
    unit_no     VARCHAR(20) UNIQUE NOT NULL,
    block       VARCHAR(5)  NOT NULL
);

-- One-time registration codes handed out by the management office (FR-01)
CREATE TABLE registration_codes (
    id          SERIAL PRIMARY KEY,
    unit_id     INT NOT NULL REFERENCES units(id),
    code_hash   TEXT NOT NULL,              -- store a hash, not the code itself
    used_at     TIMESTAMPTZ,
    expires_at  TIMESTAMPTZ NOT NULL
);

-- Residents use Telegram, so they have no password
CREATE TABLE residents (
    id                SERIAL PRIMARY KEY,
    unit_id           INT NOT NULL REFERENCES units(id),
    telegram_user_id  BIGINT UNIQUE NOT NULL,
    telegram_chat_id  BIGINT NOT NULL,
    display_name      VARCHAR(100),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Staff, contractors and admins log in to the website (FR-20, NFR-02)
CREATE TABLE staff_users (
    id               SERIAL PRIMARY KEY,
    email            VARCHAR(255) UNIQUE NOT NULL,
    password_hash    TEXT NOT NULL,
    role             VARCHAR(20) NOT NULL CHECK (role IN ('staff', 'contractor', 'admin')),
    email_verified   BOOLEAN NOT NULL DEFAULT false,
    failed_logins    INT NOT NULL DEFAULT 0,
    locked_until     TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- One-time links in the "verify your email" message (FR-20). Only a SHA-256 hash of the link token is stored.
CREATE TABLE email_verifications (
    id          SERIAL PRIMARY KEY,
    user_id     INT NOT NULL REFERENCES staff_users(id) ON DELETE CASCADE,
    token_hash  CHAR(64) UNIQUE NOT NULL,
    expires_at  TIMESTAMPTZ NOT NULL,
    used_at     TIMESTAMPTZ,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- JMB-appointed contractor companies (the "panel"). Only admins add them. (docs/WORKFLOWS.md 4.1)
-- Owner-appointed contractors are NOT stored here and get no login; see renovation_applications.
CREATE TABLE contractor_companies (
    id            SERIAL PRIMARY KEY,
    name          VARCHAR(150) UNIQUE NOT NULL,
    trade         VARCHAR(20)  NOT NULL,    -- plumbing, electrical, lift, cleaning, security, general
    active        BOOLEAN NOT NULL DEFAULT true
);
-- A contractor login (staff_users.role = 'contractor') belongs to one panel company
ALTER TABLE staff_users ADD COLUMN company_id INT REFERENCES contractor_companies(id);

-- One complaint = one ticket, shown as FF-000123
CREATE TABLE complaints (
    id                 SERIAL PRIMARY KEY,
    resident_id        INT REFERENCES residents(id),       -- NULL when staff logged it (phone, counter)
    unit_id            INT REFERENCES units(id),           -- staff-logged only; NULL = common area / not given
    source             VARCHAR(20) NOT NULL DEFAULT 'telegram'
        CHECK (source IN ('telegram', 'phone', 'walk_in', 'guardhouse')),
    logged_by          INT REFERENCES staff_users(id),     -- the staff member who typed it in
    text               VARCHAR(2000) NOT NULL,
    photo_path         TEXT,
    complaint_type     VARCHAR(20),          -- NULL until sorted
    urgency            VARCHAR(10),          -- low, normal, high, emergency
    location           VARCHAR(20),          -- common_area, own_unit, unknown
    request_type       VARCHAR(20),          -- report_problem, ask_rule, request_permission, other
    emergency_rules    TEXT[],               -- which code rules matched
    suggested_route    VARCHAR(20),          -- what the AI suggested
    route              VARCHAR(20),          -- final route by code: auto_reply, staff, approval
    route_reasons      TEXT[],               -- why code chose or changed the route (shown to staff)
    ai_reason          TEXT,
    rule_quoted        TEXT,
    draft_reply        TEXT,
    job_note           TEXT,
    status             VARCHAR(20) NOT NULL DEFAULT 'new',
    same_as            INT REFERENCES complaints(id) ON DELETE SET NULL,  -- linked: the main ticket (same problem)
    sla_due_at         TIMESTAMPTZ,          -- from urgency, see backend/app/sla.py
    approved_by        INT REFERENCES staff_users(id),
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    closed_at          TIMESTAMPTZ,
    feedback           VARCHAR(10),          -- FR-33: the resident's answer after closing: fixed / not_fixed
    feedback_at        TIMESTAMPTZ,
    feedback_asked_at  TIMESTAMPTZ,          -- when the bot asked "is it fixed?" (answers count for 7 days)
    reopened_count     INT NOT NULL DEFAULT 0,  -- times a resident said "not fixed" and the ticket reopened
    CONSTRAINT complaints_feedback_check CHECK (feedback IN ('fixed', 'not_fixed')),
    CONSTRAINT complaints_who_check CHECK ((source = 'telegram' AND resident_id IS NOT NULL)
        OR (source <> 'telegram' AND resident_id IS NULL AND logged_by IS NOT NULL)),
    CONSTRAINT complaints_status_check CHECK (status IN ('new', 'not_sorted', 'auto_replied', 'open',
        'waiting_approval', 'approved', 'rejected', 'assigned', 'in_progress', 'done', 'closed', 'linked')),
    CONSTRAINT complaints_same_as_check CHECK (same_as IS NULL OR (same_as <> id AND status IN ('linked', 'closed')))
);
CREATE INDEX complaints_same_as_idx ON complaints (same_as);
CREATE INDEX complaints_queue_idx ON complaints (status, urgency, sla_due_at);
CREATE INDEX complaints_route_idx ON complaints (route, status);

-- Work for a JMB-appointed contractor (common area only)
CREATE TABLE jobs (
    id              SERIAL PRIMARY KEY,
    complaint_id    INT NOT NULL REFERENCES complaints(id),
    company_id      INT NOT NULL REFERENCES contractor_companies(id),
    assigned_by     INT NOT NULL REFERENCES staff_users(id),
    status          VARCHAR(20) NOT NULL DEFAULT 'assigned'
        CHECK (status IN ('assigned', 'accepted', 'in_progress', 'done', 'verified', 'cancelled')),
    quote_rm        NUMERIC(10, 2),           -- above the limit -> needs approval before work starts
    quote_approved_by INT REFERENCES staff_users(id),
    contractor_note TEXT,
    photo_path      TEXT,
    overdue_emailed_at TIMESTAMPTZ,           -- the one "job overdue" email was sent (FR-32)
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Private renovation by the owner's own contractor (/renovate). Always needs JMB approval.
CREATE TABLE renovation_applications (
    id                 SERIAL PRIMARY KEY,
    resident_id        INT NOT NULL REFERENCES residents(id),
    unit_id            INT NOT NULL REFERENCES units(id),
    work_description   VARCHAR(1000) NOT NULL,
    contractor_company VARCHAR(150) NOT NULL,  -- the owner's choice; no login, no personal phone numbers
    workers            INT NOT NULL,
    start_date         DATE NOT NULL,
    end_date           DATE NOT NULL,
    code_problems      TEXT[],                -- from backend/app/renovation.py
    ai_summary         TEXT,
    status             VARCHAR(20) NOT NULL DEFAULT 'waiting_approval'
        CHECK (status IN ('waiting_approval', 'approved', 'rejected', 'in_progress', 'completed', 'deposit_refunded')),
    permit_no          VARCHAR(20) UNIQUE,     -- shown at the guardhouse (Rule 1.4)
    deposit_paid       BOOLEAN NOT NULL DEFAULT false,  -- paid at the office; no payments in FixFlow
    reviewed_by        INT REFERENCES staff_users(id),
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Timeline on the ticket page: who did what, and when
CREATE TABLE complaint_events (
    id            SERIAL PRIMARY KEY,
    complaint_id  INT NOT NULL REFERENCES complaints(id),
    actor_type    VARCHAR(20) NOT NULL,      -- resident, staff, contractor, system, ai
    actor_id      INT,
    event         VARCHAR(30) NOT NULL,      -- created, sorted, routed, auto_replied, approved, assigned, ...
    detail        TEXT,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX complaint_events_idx ON complaint_events (complaint_id, created_at);

-- House rules split into chunks for RAG search (FR-12)
CREATE TABLE house_rule_chunks (
    id          SERIAL PRIMARY KEY,
    rule_ref    VARCHAR(20) NOT NULL,       -- e.g. 'Rule 4.2'
    text        TEXT NOT NULL,
    embedding   vector(1536)                -- size depends on the embedding model
);

-- Every AI call, for cost and evaluation (NFR-10)
CREATE TABLE ai_runs (
    id              SERIAL PRIMARY KEY,
    complaint_id    INT REFERENCES complaints(id),
    step            VARCHAR(20) NOT NULL,   -- classify, draft, renovation_summary
    model           VARCHAR(50) NOT NULL,
    input_tokens    INT,
    output_tokens   INT,
    duration_ms     INT,
    cost_usd        NUMERIC(10, 6),
    ok              BOOLEAN NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Who viewed or changed what (FR-25). Never store passwords or tokens here.
CREATE TABLE audit_log (
    id          SERIAL PRIMARY KEY,
    actor_type  VARCHAR(20) NOT NULL,       -- resident, staff, contractor, admin, system
    actor_id    INT,
    action      VARCHAR(50) NOT NULL,       -- view_complaint, approve, login_failed, ...
    target      VARCHAR(50),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
