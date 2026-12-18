-- Day 9 correction (FR-45): a management company above the JMBs.
--  * New role "manager" (the higher manager / management company): opens EVERY property, sees the portfolio, contracts
--    the panel contractors and runs the properties. "admin" is now the JMB admin of the properties they were given,
--    like staff (existing admins keep Residensi).
--  * Landed estates: property kinds semi_d and terrace. Their units use street letter - row - house (A-01-07).
--  * Contractor contracts: start and end dates, and which properties each company serves.
--  * Two demo estates: Taman Seri Murni (semi-D) and Taman Bunga Raya (terrace), with units and facilities.
-- For a database that already has migration 011. Safe to run again. Run once (PowerShell, from the fixflow folder):
--   Get-Content db/migrations/012_day9_management_company.sql | docker compose exec -T db psql -U fixflow -d fixflow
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
