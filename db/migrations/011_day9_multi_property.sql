-- Improvement guide item 3 (FR-44): several properties with separate data. Everything that exists today belongs to
-- the first property, Residensi. A unit number is unique INSIDE a property, so two properties can both have A-01-03.
-- Admins (the management company) see every property; staff see only the properties in property_access.
-- For a database created before 18 Dec 2026. Safe to run again. Run once (PowerShell, from the fixflow folder):
--   Get-Content db/migrations/011_day9_multi_property.sql | docker compose exec -T db psql -U fixflow -d fixflow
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
