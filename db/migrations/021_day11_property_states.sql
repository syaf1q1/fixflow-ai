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
