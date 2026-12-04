-- Phase 3: editable budgets, concurrent-safe reservations, embeddings, narration cache.

CREATE TABLE IF NOT EXISTS budget_settings (
    user_id            TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    monthly_eur        REAL NOT NULL DEFAULT 150,
    per_production_eur REAL NOT NULL DEFAULT 35,
    provider_caps_json TEXT NOT NULL DEFAULT '{}',   -- per production, EUR: {"runway": 12, "openai": 6, ...}
    allow_video_generation INTEGER NOT NULL DEFAULT 1,
    updated_at         TEXT NOT NULL
);

-- Money promised to in-flight paid calls; counted as spent until released.
CREATE TABLE IF NOT EXISTS budget_reservations (
    id            TEXT PRIMARY KEY,
    owner_id      TEXT NOT NULL,
    production_id TEXT,
    agent         TEXT,
    provider      TEXT,
    amount_usd    REAL NOT NULL,
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_resv_owner ON budget_reservations(owner_id);

ALTER TABLE library_assets ADD COLUMN embedding BLOB;
ALTER TABLE library_assets ADD COLUMN embedding_model TEXT;
ALTER TABLE library_assets ADD COLUMN vision_json TEXT;

CREATE TABLE IF NOT EXISTS narration_cache (
    cache_key   TEXT PRIMARY KEY,               -- sha256(provider, voice, model, settings, text, context)
    owner_id    TEXT NOT NULL,
    provider    TEXT NOT NULL,
    storage_key TEXT NOT NULL,
    duration_s  REAL,
    words_json  TEXT NOT NULL DEFAULT '[]',
    timing_source TEXT NOT NULL,
    cost_usd    REAL NOT NULL DEFAULT 0,
    hits        INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);
