-- HuniOne database tables. Runs once when the PostgreSQL container is first created.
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
    deposit_paid       BOOLEAN NOT NULL DEFAULT false,  -- paid at the office; no payments in HuniOne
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

-- FR-44: several properties (the same statements as db/migrations/011_day9_multi_property.sql)
CREATE TABLE IF NOT EXISTS properties (
    id           SERIAL PRIMARY KEY,
    code         VARCHAR(20) NOT NULL UNIQUE,          -- short name, e.g. RESIDENSI
    name         VARCHAR(80) NOT NULL,
    kind         VARCHAR(20) NOT NULL DEFAULT 'condominium' CHECK (kind IN ('condominium', 'serviced_apartment')),
    address      VARCHAR(200),
    active       BOOLEAN NOT NULL DEFAULT true,        -- inactive: still visible, nothing new can be added
    archived_at  TIMESTAMPTZ,                          -- left our management: history kept, hidden from switchers
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
INSERT INTO properties (id, code, name, kind) VALUES (1, 'RESIDENSI', 'Residensi', 'condominium') ON CONFLICT (id) DO NOTHING;
SELECT setval('properties_id_seq', GREATEST((SELECT max(id) FROM properties), 1));

CREATE TABLE IF NOT EXISTS property_access (            -- which properties a STAFF account may open
    staff_id     INT NOT NULL REFERENCES staff_users(id) ON DELETE CASCADE,
    property_id  INT NOT NULL REFERENCES properties(id),
    granted_by   INT REFERENCES staff_users(id) ON DELETE SET NULL,
    granted_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (staff_id, property_id)
);
ALTER TABLE property_access DROP CONSTRAINT IF EXISTS property_access_granted_by_fkey;
ALTER TABLE property_access ADD CONSTRAINT property_access_granted_by_fkey
    FOREIGN KEY (granted_by) REFERENCES staff_users(id) ON DELETE SET NULL;
-- Every existing staff account keeps working: it gets Residensi.
INSERT INTO property_access (staff_id, property_id) SELECT id, 1 FROM staff_users WHERE role = 'staff'
ON CONFLICT DO NOTHING;

ALTER TABLE units ADD COLUMN IF NOT EXISTS property_id INT NOT NULL DEFAULT 1 REFERENCES properties(id);
ALTER TABLE units DROP CONSTRAINT IF EXISTS units_unit_no_key;
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'units_property_unit_key') THEN
        ALTER TABLE units ADD CONSTRAINT units_property_unit_key UNIQUE (property_id, unit_no);
    END IF;
END $$;

ALTER TABLE complaints ADD COLUMN IF NOT EXISTS property_id INT REFERENCES properties(id);
UPDATE complaints SET property_id = 1 WHERE property_id IS NULL;
ALTER TABLE complaints ALTER COLUMN property_id SET NOT NULL;
CREATE INDEX IF NOT EXISTS complaints_property_idx ON complaints (property_id, status);
-- A new ticket takes the property of its unit (the resident's unit, or the unit staff typed). Tickets without a unit
-- (common-area reports logged by staff, scheduled maintenance) are given the property by the code.
CREATE OR REPLACE FUNCTION complaints_set_property() RETURNS trigger AS $$
BEGIN
    IF NEW.property_id IS NULL THEN
        SELECT u.property_id INTO NEW.property_id FROM units u
        WHERE u.id = COALESCE(NEW.unit_id, (SELECT r.unit_id FROM residents r WHERE r.id = NEW.resident_id));
    END IF;
    RETURN NEW;  -- still NULL: the NOT NULL rule refuses the ticket, like any other missing value
END $$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS complaints_property ON complaints;
CREATE TRIGGER complaints_property BEFORE INSERT ON complaints FOR EACH ROW EXECUTE FUNCTION complaints_set_property();

ALTER TABLE assets ADD COLUMN IF NOT EXISTS property_id INT NOT NULL DEFAULT 1 REFERENCES properties(id);
ALTER TABLE facilities ADD COLUMN IF NOT EXISTS property_id INT NOT NULL DEFAULT 1 REFERENCES properties(id);
ALTER TABLE facilities DROP CONSTRAINT IF EXISTS facilities_code_key;
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'facilities_property_code_key') THEN
        ALTER TABLE facilities ADD CONSTRAINT facilities_property_code_key UNIQUE (property_id, code);
    END IF;
END $$;

-- Fee and water settings per property (one row each).
ALTER TABLE fee_settings ADD COLUMN IF NOT EXISTS property_id INT REFERENCES properties(id);
UPDATE fee_settings SET property_id = 1 WHERE property_id IS NULL;
ALTER TABLE fee_settings DROP CONSTRAINT IF EXISTS fee_settings_id_check;
ALTER TABLE fee_settings ALTER COLUMN id DROP DEFAULT;
CREATE SEQUENCE IF NOT EXISTS fee_settings_id_seq OWNED BY fee_settings.id;
SELECT setval('fee_settings_id_seq', GREATEST((SELECT max(id) FROM fee_settings), 1));
ALTER TABLE fee_settings ALTER COLUMN id SET DEFAULT nextval('fee_settings_id_seq');
ALTER TABLE fee_settings ALTER COLUMN property_id SET NOT NULL;
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fee_settings_property_key') THEN
        ALTER TABLE fee_settings ADD CONSTRAINT fee_settings_property_key UNIQUE (property_id);
    END IF;
END $$;

-- FR-45: the management company, landed estates and contractor contracts (as migration 012)
ALTER TABLE staff_users DROP CONSTRAINT IF EXISTS staff_users_role_check;
ALTER TABLE staff_users ADD CONSTRAINT staff_users_role_check CHECK (role IN ('staff', 'contractor', 'admin', 'manager'));
INSERT INTO property_access (staff_id, property_id) SELECT id, 1 FROM staff_users WHERE role = 'admin'
ON CONFLICT DO NOTHING;

ALTER TABLE properties DROP CONSTRAINT IF EXISTS properties_kind_check;
ALTER TABLE properties ADD CONSTRAINT properties_kind_check
    CHECK (kind IN ('condominium', 'serviced_apartment', 'semi_d', 'terrace'));

ALTER TABLE contractor_companies ADD COLUMN IF NOT EXISTS contract_start DATE;
ALTER TABLE contractor_companies ADD COLUMN IF NOT EXISTS contract_end DATE;
ALTER TABLE contractor_companies ADD COLUMN IF NOT EXISTS contract_note VARCHAR(200);
CREATE TABLE IF NOT EXISTS company_properties (          -- which properties a panel company is contracted for
    company_id   INT NOT NULL REFERENCES contractor_companies(id) ON DELETE CASCADE,
    property_id  INT NOT NULL REFERENCES properties(id),
    PRIMARY KEY (company_id, property_id)
);
INSERT INTO company_properties (company_id, property_id) SELECT id, 1 FROM contractor_companies ON CONFLICT DO NOTHING;

-- Demo landed estates (mock data). Residents of landed houses pay the water company directly (no JMB water bills).
INSERT INTO properties (code, name, kind, address) VALUES
    ('SERI-MURNI', 'Taman Seri Murni', 'semi_d', 'Jalan Murni, Seremban (mock)'),
    ('BUNGA-RAYA', 'Taman Bunga Raya', 'terrace', 'Jalan Bunga Raya, Kajang (mock)')
ON CONFLICT (code) DO NOTHING;
INSERT INTO units (property_id, unit_no, block)
SELECT p.id, s.street || '-' || lpad(r::text, 2, '0') || '-' || lpad(h::text, 2, '0'), s.street
FROM properties p
JOIN (VALUES ('SERI-MURNI', 'A'), ('SERI-MURNI', 'B'), ('BUNGA-RAYA', 'A'), ('BUNGA-RAYA', 'B'), ('BUNGA-RAYA', 'C'))
     AS s(code, street) ON s.code = p.code
CROSS JOIN generate_series(1, 2) r
CROSS JOIN LATERAL generate_series(1, CASE WHEN p.code = 'SERI-MURNI' THEN 10 ELSE 12 END) h
ON CONFLICT (property_id, unit_no) DO NOTHING;
INSERT INTO fee_settings (property_id, monthly_fee_rm, water_managed)
SELECT id, CASE WHEN code = 'SERI-MURNI' THEN 120 ELSE 90 END, false FROM properties
WHERE code IN ('SERI-MURNI', 'BUNGA-RAYA')
ON CONFLICT (property_id) DO NOTHING;
INSERT INTO facilities (property_id, code, name, opens_at, closes_at, slot_minutes, capacity, needs_approval)
SELECT p.id, f.code, f.name, f.opens::time, f.closes::time, f.slot, f.cap, f.approval
FROM properties p CROSS JOIN (VALUES
    ('hall', 'Community hall', '09:00', '23:00', 180, 1, true),
    ('court', 'Futsal court', '07:00', '22:00', 60, 1, false)) AS f(code, name, opens, closes, slot, cap, approval)
WHERE p.code IN ('SERI-MURNI', 'BUNGA-RAYA')
ON CONFLICT (property_id, code) DO NOTHING;
-- Landed estates use the general, cleaning, security and electrical companies (no lifts).
INSERT INTO company_properties (company_id, property_id)
SELECT c.id, p.id FROM contractor_companies c CROSS JOIN properties p
WHERE p.code IN ('SERI-MURNI', 'BUNGA-RAYA') AND c.trade <> 'lift'
ON CONFLICT DO NOTHING;

-- FR-46: property life cycle, account removal, services and booking settings (as migration 013)
ALTER TABLE properties DROP CONSTRAINT IF EXISTS properties_kind_check;
ALTER TABLE properties ADD CONSTRAINT properties_kind_check
    CHECK (kind IN ('condominium', 'serviced_apartment', 'apartment', 'semi_d', 'terrace'));
ALTER TABLE properties ADD COLUMN IF NOT EXISTS exported_at TIMESTAMPTZ;   -- last full export (needed before a delete)

ALTER TABLE staff_users ADD COLUMN IF NOT EXISTS deactivated_at TIMESTAMPTZ;  -- set: cannot log in, hidden from lists

CREATE TABLE IF NOT EXISTS property_services (
    property_id   INT NOT NULL REFERENCES properties(id),
    service_code  VARCHAR(30) NOT NULL,
    enabled       BOOLEAN NOT NULL,
    PRIMARY KEY (property_id, service_code)
);

ALTER TABLE facilities ADD COLUMN IF NOT EXISTS purpose VARCHAR(80);
ALTER TABLE facilities ADD COLUMN IF NOT EXISTS fee_rm NUMERIC(8, 2) NOT NULL DEFAULT 0 CHECK (fee_rm >= 0);
ALTER TABLE facilities ADD COLUMN IF NOT EXISTS deposit_rm NUMERIC(8, 2) NOT NULL DEFAULT 0 CHECK (deposit_rm >= 0);
ALTER TABLE facilities ADD COLUMN IF NOT EXISTS max_guests INT CHECK (max_guests IS NULL OR max_guests > 0);
ALTER TABLE facilities ADD COLUMN IF NOT EXISTS max_slots INT NOT NULL DEFAULT 1 CHECK (max_slots BETWEEN 1 AND 12);

-- Two more panel companies for the landed estates' services (grass, trees, pests) – mock names.
INSERT INTO contractor_companies (name, trade, active)
SELECT v.name, v.trade, true FROM (VALUES ('Contoh Landskap Hijau Enterprise', 'landscaping'),
                                          ('Contoh Kawalan Perosak Sdn Bhd', 'pest_control')) AS v(name, trade)
WHERE NOT EXISTS (SELECT 1 FROM contractor_companies c WHERE c.name = v.name);
INSERT INTO company_properties (company_id, property_id)
SELECT c.id, p.id FROM contractor_companies c CROSS JOIN properties p
WHERE c.name IN ('Contoh Landskap Hijau Enterprise', 'Contoh Kawalan Perosak Sdn Bhd') AND p.archived_at IS NULL
ON CONFLICT DO NOTHING;

-- FR-47: residents added by the office, confirmed by email, linked by phone in Telegram (as migration 014)
CREATE TABLE IF NOT EXISTS resident_profiles (
    id                SERIAL PRIMARY KEY,
    unit_id           INT NOT NULL REFERENCES units(id),
    full_name         VARCHAR(100) NOT NULL,
    email             VARCHAR(255) NOT NULL,
    phone             VARCHAR(16) NOT NULL CHECK (phone ~ '^[0-9]{9,15}$'),  -- digits with country code: 60123456789
    occupant          VARCHAR(10) NOT NULL DEFAULT 'owner' CHECK (occupant IN ('owner', 'tenant')),
    token_hash        CHAR(64) UNIQUE,                 -- SHA-256 of the email link token (never the token)
    token_expires_at  TIMESTAMPTZ,
    email_verified_at TIMESTAMPTZ,
    resident_id       INT UNIQUE REFERENCES residents(id) ON DELETE SET NULL,  -- set when Telegram is linked
    created_by        INT REFERENCES staff_users(id) ON DELETE SET NULL,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    moved_out_at      TIMESTAMPTZ
);
-- One person per phone number while they live here (the bot finds them by it).
CREATE UNIQUE INDEX IF NOT EXISTS resident_profiles_phone_active ON resident_profiles (phone) WHERE moved_out_at IS NULL;
CREATE INDEX IF NOT EXISTS resident_profiles_unit_idx ON resident_profiles (unit_id);
-- Moved out: the Telegram link is removed (ids replaced by the negative row id), so the bot no longer knows them and
-- the same Telegram account can register again elsewhere; their tickets stay with the unit.
ALTER TABLE residents ADD COLUMN IF NOT EXISTS left_at TIMESTAMPTZ;

-- FR-48: booking fees, deposits, receipts, reminders and the AI booking assistant (as migration 015)
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS guests INT CHECK (guests IS NULL OR guests > 0);
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS fee_rm NUMERIC(8, 2) NOT NULL DEFAULT 0;
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS deposit_rm NUMERIC(8, 2) NOT NULL DEFAULT 0;
-- free: nothing to pay; unpaid: waiting; receipt_sent: the resident sent a photo of the receipt; paid: staff checked it
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS payment VARCHAR(12) NOT NULL DEFAULT 'free'
    CHECK (payment IN ('free', 'unpaid', 'receipt_sent', 'paid'));
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS receipt_path VARCHAR(100);
-- none: no deposit; held: paid and kept until after use; refunded / kept (damage, not cleaned: with a note)
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS deposit_status VARCHAR(10) NOT NULL DEFAULT 'none'
    CHECK (deposit_status IN ('none', 'held', 'refunded', 'kept'));
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS reminded_at TIMESTAMPTZ;   -- the day-before Telegram reminder (once)
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS source VARCHAR(10) NOT NULL DEFAULT 'command'
    CHECK (source IN ('command', 'agent'));

-- FR-49: property contacts and announcements (as migration 016)
ALTER TABLE properties ADD COLUMN IF NOT EXISTS guardhouse_phone VARCHAR(30);
ALTER TABLE properties ADD COLUMN IF NOT EXISTS office_phone VARCHAR(30);
ALTER TABLE properties ADD COLUMN IF NOT EXISTS office_email VARCHAR(255);
ALTER TABLE properties ADD COLUMN IF NOT EXISTS office_hours VARCHAR(120);
-- Mock numbers for the demo properties (change them on the Properties page).
UPDATE properties SET guardhouse_phone = COALESCE(guardhouse_phone, '03-0000 0000'),
                      office_phone = COALESCE(office_phone, '03-0000 0001'),
                      office_hours = COALESCE(office_hours, 'Mon-Fri 9 am - 5 pm, Sat 9 am - 1 pm');

CREATE TABLE IF NOT EXISTS announcements (
    id           SERIAL PRIMARY KEY,
    property_id  INT NOT NULL REFERENCES properties(id),
    title        VARCHAR(120) NOT NULL,
    body         VARCHAR(2000) NOT NULL,
    created_by   INT REFERENCES staff_users(id) ON DELETE SET NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    sent_count   INT NOT NULL DEFAULT 0,     -- residents who got it on Telegram
    failed_count INT NOT NULL DEFAULT 0      -- blocked the bot, etc.
);
CREATE INDEX IF NOT EXISTS announcements_property_idx ON announcements (property_id, created_at DESC);

-- FR-51/52: languages, voice and video, Google Calendar (as migration 017)
ALTER TABLE complaints ADD COLUMN IF NOT EXISTS language VARCHAR(5);      -- zh or ta (NULL = Malay or English)
ALTER TABLE complaints ADD COLUMN IF NOT EXISTS text_en TEXT;             -- English translation for staff
ALTER TABLE complaints ADD COLUMN IF NOT EXISTS input_kind VARCHAR(10) NOT NULL DEFAULT 'text';  -- text, voice, video
ALTER TABLE residents ADD COLUMN IF NOT EXISTS language VARCHAR(5);       -- the language of their last message

ALTER TABLE bookings ADD COLUMN IF NOT EXISTS request_text TEXT;          -- the resident's own words (AI assistant)
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS request_text_en TEXT;       -- English translation for staff
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS request_language VARCHAR(5);
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS calendar_event_id VARCHAR(255);
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS calendar_status VARCHAR(10) NOT NULL DEFAULT 'none';
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS emailed_at TIMESTAMPTZ;     -- confirmation email sent
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS sync_error VARCHAR(300);
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS sync_attempts INT NOT NULL DEFAULT 0;
DO $$ BEGIN
    ALTER TABLE bookings ADD CONSTRAINT bookings_calendar_status_check
        CHECK (calendar_status IN ('none', 'added', 'failed', 'removed', 'off'));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
-- Day 10 (FR-52): keep the resident's voice note or video with the ticket, so staff can play it.
-- The file is in uploads/ (random name, like photos); only the file name is stored. Safe to run again.
ALTER TABLE complaints ADD COLUMN IF NOT EXISTS media_path VARCHAR(100);

-- Day 11 (FR-55): property map locations (db/migrations/019_day11_manager_map.sql)
ALTER TABLE properties ADD COLUMN IF NOT EXISTS latitude  NUMERIC(9, 6);
ALTER TABLE properties ADD COLUMN IF NOT EXISTS longitude NUMERIC(9, 6);
UPDATE properties SET latitude = 3.134600, longitude = 101.686500 WHERE code = 'RESIDENSI'  AND latitude IS NULL;
UPDATE properties SET latitude = 2.725800, longitude = 101.937800 WHERE code = 'SERI-MURNI' AND latitude IS NULL;
UPDATE properties SET latitude = 2.992800, longitude = 101.787700 WHERE code = 'BUNGA-RAYA' AND latitude IS NULL;

-- Day 11 (FR-56, FR-57): holidays, HQ notifications, announcement categories (db/migrations/020_day11_hq_notices.sql)

-- FR-56: a JMB office closed for a holiday. Telegram complaints, emergencies and bookings keep working; the bot tells
-- residents the office is closed and when it reopens. Cancelled holidays stay for the record.
CREATE TABLE IF NOT EXISTS property_holidays (
    id                 SERIAL PRIMARY KEY,
    property_id        INTEGER NOT NULL REFERENCES properties(id),
    title              TEXT NOT NULL,
    starts_on          DATE NOT NULL,
    ends_on            DATE NOT NULL,
    reopens_on         DATE NOT NULL,
    emergency_phone    TEXT,
    notify_residents   BOOLEAN NOT NULL DEFAULT true,
    created_by         INTEGER REFERENCES staff_users(id),
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    cancelled_at       TIMESTAMPTZ,
    reopened_notice_at TIMESTAMPTZ,
    CHECK (ends_on >= starts_on AND reopens_on > ends_on)
);
CREATE INDEX IF NOT EXISTS property_holidays_dates_idx ON property_holidays (property_id, starts_on, ends_on);

-- FR-57: what happened in each branch, for HQ (and the branch's own office). Each login keeps its own "read".
CREATE TABLE IF NOT EXISTS notifications (
    id           BIGSERIAL PRIMARY KEY,
    property_id  INTEGER REFERENCES properties(id),
    category     TEXT NOT NULL CHECK (category IN ('emergency', 'escalated', 'holiday', 'reopened', 'announcement')),
    urgent       BOOLEAN NOT NULL DEFAULT false,
    title        TEXT NOT NULL,
    body         TEXT NOT NULL DEFAULT '',
    link         TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS notifications_property_idx ON notifications (property_id, created_at DESC);
CREATE TABLE IF NOT EXISTS notification_reads (
    notification_id BIGINT NOT NULL REFERENCES notifications(id) ON DELETE CASCADE,
    staff_id        INTEGER NOT NULL REFERENCES staff_users(id) ON DELETE CASCADE,
    read_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (notification_id, staff_id)
);

-- FR-49 extended: a category, and an optional later sending time. Sent ones have sent_at.
ALTER TABLE announcements ADD COLUMN IF NOT EXISTS category TEXT NOT NULL DEFAULT 'general';
ALTER TABLE announcements ADD COLUMN IF NOT EXISTS send_at TIMESTAMPTZ;
ALTER TABLE announcements ADD COLUMN IF NOT EXISTS sent_at TIMESTAMPTZ;
UPDATE announcements SET sent_at = created_at WHERE sent_at IS NULL AND send_at IS NULL;

-- Day 11 (FR-58): the HQ map groups properties by state. Each property records its state or federal territory,
-- city and postcode. New properties must give a state; older rows are filled in below (mock locations).
ALTER TABLE properties ADD COLUMN IF NOT EXISTS state TEXT;
ALTER TABLE properties ADD COLUMN IF NOT EXISTS city TEXT;
ALTER TABLE properties ADD COLUMN IF NOT EXISTS postcode TEXT;
ALTER TABLE properties DROP CONSTRAINT IF EXISTS properties_state_check;
ALTER TABLE properties ADD CONSTRAINT properties_state_check CHECK (state IS NULL OR state IN (
    'Johor', 'Kedah', 'Kelantan', 'Melaka', 'Negeri Sembilan', 'Pahang', 'Perak', 'Perlis', 'Pulau Pinang', 'Sabah',
    'Sarawak', 'Selangor', 'Terengganu', 'Kuala Lumpur', 'Labuan', 'Putrajaya'));
ALTER TABLE properties DROP CONSTRAINT IF EXISTS properties_postcode_check;
ALTER TABLE properties ADD CONSTRAINT properties_postcode_check CHECK (postcode IS NULL OR postcode ~ '^[0-9]{5}$');
UPDATE properties SET state = 'Kuala Lumpur', city = 'Kuala Lumpur', postcode = '50470' WHERE code = 'RESIDENSI' AND state IS NULL;
UPDATE properties SET state = 'Negeri Sembilan', city = 'Seremban', postcode = '70450' WHERE code = 'SERI-MURNI' AND state IS NULL;
UPDATE properties SET state = 'Selangor', city = 'Kajang', postcode = '43000' WHERE code = 'BUNGA-RAYA' AND state IS NULL;
UPDATE properties SET state = 'Selangor', city = 'Semenyih', postcode = '43500' WHERE code = 'ECO-MAJ' AND state IS NULL;
