CREATE TABLE IF NOT EXISTS directory_attempt (
 listing TEXT PRIMARY KEY REFERENCES directory(listing) ON DELETE CASCADE,
 attempted INTEGER NOT NULL
);
