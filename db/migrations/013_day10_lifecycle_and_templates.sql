-- Day 10 (FR-46): the management company's full control, and one configurable system for four property types.
--  * Property type "apartment" (with condominium, serviced apartment, semi-D, terrace).
--  * Staff accounts can be switched off (deactivated_at) or removed (anonymised when they have history).
--  * Properties: archive = hold the data; export (exported_at) before a permanent delete.
--  * The services each property offers (property_services; defaults per type in backend/app/catalogue.py).
--  * Booking settings on facilities: fee, deposit, most guests and longest booking (used by the booking agent).
-- For a database that already has migration 012. Safe to run again. Run once (PowerShell, from the fixflow folder):
--   Get-Content db/migrations/013_day10_lifecycle_and_templates.sql | docker compose exec -T db psql -U fixflow -d fixflow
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
