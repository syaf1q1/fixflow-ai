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
        CHECK (source IN ('telegram', 'phone', 'walk_in', 'guardhouse', 'schedule')),  -- schedule: FR-39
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
    owner_id           INT REFERENCES staff_users(id) ON DELETE SET NULL,  -- FR-37: the responsible staff member
    escalated_at       TIMESTAMPTZ,          -- FR-37: when the managers were told (overdue or by hand)
    CONSTRAINT complaints_feedback_check CHECK (feedback IN ('fixed', 'not_fixed')),
    CONSTRAINT complaints_who_check CHECK ((source = 'telegram' AND resident_id IS NOT NULL)
        OR (source IN ('phone', 'walk_in', 'guardhouse') AND resident_id IS NULL AND logged_by IS NOT NULL)
        OR (source = 'schedule' AND resident_id IS NULL)),
    CONSTRAINT complaints_status_check CHECK (status IN ('new', 'not_sorted', 'auto_replied', 'open',
        'waiting_approval', 'approved', 'rejected', 'assigned', 'in_progress', 'done', 'closed', 'linked')),
    CONSTRAINT complaints_same_as_check CHECK (same_as IS NULL OR (same_as <> id AND status IN ('linked', 'closed')))
);
CREATE INDEX complaints_same_as_idx ON complaints (same_as);
CREATE INDEX complaints_queue_idx ON complaints (status, urgency, sla_due_at);
CREATE INDEX complaints_route_idx ON complaints (route, status);

-- Work for a JMB-appointed contractor (common area only)
-- FR-39: scheduled preventive maintenance (assets and their visits)
CREATE TABLE assets (
    id             SERIAL PRIMARY KEY,
    name           VARCHAR(120) NOT NULL,        -- what is serviced, e.g. "Swimming pool maintenance"
    location       VARCHAR(120) NOT NULL,        -- where, e.g. "Block A, level 5 pool deck"
    block          VARCHAR(5),
    category       VARCHAR(20) NOT NULL CHECK (category IN ('pool', 'gym', 'lift', 'landscaping', 'cleaning',
                                                            'water_tank', 'electrical', 'other')),
    company_id     INT NOT NULL REFERENCES contractor_companies(id),
    checklist      TEXT NOT NULL,                -- one task per line, sent with every job
    interval_days  INT NOT NULL CHECK (interval_days BETWEEN 1 AND 366),
    next_due       DATE NOT NULL,                -- the next service visit (Malaysia date)
    active         BOOLEAN NOT NULL DEFAULT true,
    created_by     INT NOT NULL REFERENCES staff_users(id),  -- receives the contractor's step emails
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- One row per asset and date: running the scheduler twice never makes a second visit.
CREATE TABLE maintenance_visits (
    id            SERIAL PRIMARY KEY,
    asset_id      INT NOT NULL REFERENCES assets(id),
    due_date      DATE NOT NULL,
    complaint_id  INT NOT NULL REFERENCES complaints(id),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (asset_id, due_date)
);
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

ALTER TABLE complaints ADD COLUMN asset_id INT REFERENCES assets(id);  -- FR-39: the asset of a scheduled visit

-- FR-40 / FR-41: monthly maintenance fees, payments and reminders
ALTER TABLE units ADD COLUMN billing_email VARCHAR(255);  -- where fee reminders go (set by staff)
-- One row of settings (one property for now; Phase 2 makes this per property).
CREATE TABLE fee_settings (
    id                 INT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    monthly_fee_rm     NUMERIC(10, 2) NOT NULL DEFAULT 250 CHECK (monthly_fee_rm > 0),
    reminder_day       INT NOT NULL DEFAULT 25 CHECK (reminder_day BETWEEN 1 AND 28),  -- "please pay" reminder
    cutoff_day         INT NOT NULL DEFAULT 28 CHECK (cutoff_day BETWEEN 1 AND 28),    -- payment cutoff
    followup_hour      INT NOT NULL DEFAULT 8 CHECK (followup_hour BETWEEN 0 AND 23)   -- day after cutoff, this hour
);
INSERT INTO fee_settings (id) VALUES (1) ON CONFLICT (id) DO NOTHING;

CREATE TABLE fee_invoices (
    id          SERIAL PRIMARY KEY,
    unit_id     INT NOT NULL REFERENCES units(id),
    period      DATE NOT NULL CHECK (EXTRACT(DAY FROM period) = 1),  -- the month, as its first day
    amount_rm   NUMERIC(10, 2) NOT NULL CHECK (amount_rm > 0),
    issued_by   INT REFERENCES staff_users(id),
    issued_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (unit_id, period)
);
CREATE TABLE fee_payments (
    id           SERIAL PRIMARY KEY,
    invoice_id   INT NOT NULL REFERENCES fee_invoices(id),
    amount_rm    NUMERIC(10, 2) NOT NULL CHECK (amount_rm > 0),
    paid_on      DATE NOT NULL,
    method       VARCHAR(20) NOT NULL CHECK (method IN ('cash', 'transfer', 'cheque', 'card')),
    reference    VARCHAR(60),
    recorded_by  INT NOT NULL REFERENCES staff_users(id),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX fee_payments_invoice_idx ON fee_payments (invoice_id);
-- One reminder of each kind per invoice. A failed email stays 'failed' and is tried again on the next run.
CREATE TABLE fee_reminders (
    id          SERIAL PRIMARY KEY,
    invoice_id  INT NOT NULL REFERENCES fee_invoices(id),
    kind        VARCHAR(10) NOT NULL CHECK (kind IN ('due_soon', 'overdue')),
    status      VARCHAR(10) NOT NULL CHECK (status IN ('sent', 'failed')),
    balance_rm  NUMERIC(10, 2) NOT NULL,
    sent_to     VARCHAR(255),
    attempts    INT NOT NULL DEFAULT 1,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (invoice_id, kind)
);

-- FR-42: facility bookings
CREATE TABLE facilities (
    id              SERIAL PRIMARY KEY,
    code            VARCHAR(20) NOT NULL UNIQUE,      -- what residents type: /book hall ...
    name            VARCHAR(80) NOT NULL,
    opens_at        TIME NOT NULL,
    closes_at       TIME NOT NULL CHECK (closes_at > opens_at),
    slot_minutes    INT NOT NULL CHECK (slot_minutes BETWEEN 30 AND 480),
    capacity        INT NOT NULL DEFAULT 1 CHECK (capacity BETWEEN 1 AND 200),  -- 1 = exclusive
    needs_approval  BOOLEAN NOT NULL DEFAULT true,    -- false: confirmed at once when there is room
    active          BOOLEAN NOT NULL DEFAULT true
);
CREATE TABLE facility_closures (
    id           SERIAL PRIMARY KEY,
    facility_id  INT NOT NULL REFERENCES facilities(id),
    starts_at    TIMESTAMPTZ NOT NULL,
    ends_at      TIMESTAMPTZ NOT NULL CHECK (ends_at > starts_at),
    reason       VARCHAR(120) NOT NULL,
    created_by   INT REFERENCES staff_users(id)
);
CREATE TABLE bookings (
    id           SERIAL PRIMARY KEY,
    facility_id  INT NOT NULL REFERENCES facilities(id),
    resident_id  INT NOT NULL REFERENCES residents(id),
    starts_at    TIMESTAMPTZ NOT NULL,
    ends_at      TIMESTAMPTZ NOT NULL CHECK (ends_at > starts_at),
    status       VARCHAR(12) NOT NULL CHECK (status IN ('requested', 'confirmed', 'rejected', 'cancelled')),
    note         VARCHAR(300),                        -- staff reason when rejected
    decided_by   INT REFERENCES staff_users(id),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX bookings_slot_idx ON bookings (facility_id, starts_at);
-- Mock facilities for the demo condo (Malaysia time). Change them on the Bookings page.
INSERT INTO facilities (code, name, opens_at, closes_at, slot_minutes, capacity, needs_approval) VALUES
    ('hall', 'Multipurpose hall', '09:00', '23:00', 180, 1, true),
    ('bbq', 'BBQ area', '10:00', '23:00', 180, 1, true),
    ('badminton', 'Badminton court', '07:00', '22:00', 60, 1, false),
    ('meeting', 'Meeting room', '09:00', '21:00', 60, 1, false),
    ('pool', 'Swimming pool', '07:00', '21:00', 60, 20, false),
    ('gym', 'Gym', '06:00', '23:00', 60, 8, false)
ON CONFLICT (code) DO NOTHING;

-- FR-43: water bills from meter readings
ALTER TABLE fee_settings ADD COLUMN water_managed BOOLEAN NOT NULL DEFAULT true;
ALTER TABLE fee_settings ADD COLUMN water_tier1_m3 NUMERIC(8, 1) NOT NULL DEFAULT 20;      -- first block
ALTER TABLE fee_settings ADD COLUMN water_tier1_rate NUMERIC(8, 2) NOT NULL DEFAULT 0.57;  -- RM per m3
ALTER TABLE fee_settings ADD COLUMN water_tier2_rate NUMERIC(8, 2) NOT NULL DEFAULT 1.03;  -- above it
ALTER TABLE fee_settings ADD COLUMN water_minimum_rm NUMERIC(8, 2) NOT NULL DEFAULT 6.00;  -- per bill
CREATE TABLE water_readings (
    id            SERIAL PRIMARY KEY,
    unit_id       INT NOT NULL REFERENCES units(id),
    period        DATE NOT NULL CHECK (EXTRACT(DAY FROM period) = 1),
    previous_m3   NUMERIC(10, 1) NOT NULL CHECK (previous_m3 >= 0),
    current_m3    NUMERIC(10, 1) NOT NULL,
    consumption_m3 NUMERIC(10, 1) NOT NULL CHECK (consumption_m3 >= 0),
    amount_rm     NUMERIC(10, 2) NOT NULL CHECK (amount_rm >= 0),
    flag          VARCHAR(160),                  -- why the reading needs a second look (NULL = looks normal)
    status        VARCHAR(10) NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'issued')),
    read_by       INT NOT NULL REFERENCES staff_users(id),
    verified_by   INT REFERENCES staff_users(id),
    issued_at     TIMESTAMPTZ,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (current_m3 >= previous_m3),
    UNIQUE (unit_id, period)
);
CREATE TABLE water_reading_changes (
    id           SERIAL PRIMARY KEY,
    reading_id   INT NOT NULL REFERENCES water_readings(id),
    old_current  NUMERIC(10, 1) NOT NULL,
    new_current  NUMERIC(10, 1) NOT NULL,
    reason       VARCHAR(200) NOT NULL,
    changed_by   INT NOT NULL REFERENCES staff_users(id),
    changed_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
