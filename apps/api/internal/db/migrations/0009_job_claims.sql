-- Each lease gets its own token so expired workers cannot change a new claim.
ALTER TABLE jobs ADD COLUMN claim UUID;
