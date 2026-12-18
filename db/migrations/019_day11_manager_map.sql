-- Day 11 (FR-55): the management company's property map. Each property keeps where it is (mock locations).
ALTER TABLE properties ADD COLUMN IF NOT EXISTS latitude  NUMERIC(9, 6);
ALTER TABLE properties ADD COLUMN IF NOT EXISTS longitude NUMERIC(9, 6);
UPDATE properties SET latitude = 3.134600, longitude = 101.686500 WHERE code = 'RESIDENSI'  AND latitude IS NULL;
UPDATE properties SET latitude = 2.725800, longitude = 101.937800 WHERE code = 'SERI-MURNI' AND latitude IS NULL;
UPDATE properties SET latitude = 2.992800, longitude = 101.787700 WHERE code = 'BUNGA-RAYA' AND latitude IS NULL;
