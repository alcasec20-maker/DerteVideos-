-- Art direction (pre-production), live events, scene versions.
CREATE TABLE IF NOT EXISTS production_events (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    production_id TEXT NOT NULL REFERENCES productions(id) ON DELETE CASCADE,
    type          TEXT NOT NULL,
    scene         INTEGER,
    agent         TEXT,
    message       TEXT NOT NULL DEFAULT '',
    data_json     TEXT NOT NULL DEFAULT '{}',
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pevents ON production_events(production_id, id);
ALTER TABLE budget_settings ADD COLUMN preproduction_eur REAL NOT NULL DEFAULT 2.0;
