-- Phase 2: autonomous multi-agent productions, persistent library, budgets.

CREATE TABLE IF NOT EXISTS productions (
    id            TEXT PRIMARY KEY,
    project_id    TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    owner_id      TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    command       TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'planning'
                  CHECK (status IN ('planning','running','needs_input','paused','assembling','completed','failed','cancelled')),
    mode          TEXT NOT NULL DEFAULT 'autonomous' CHECK (mode IN ('autonomous','manual')),
    spec_json     TEXT NOT NULL DEFAULT '{}',   -- director's production spec
    state_json    TEXT NOT NULL DEFAULT '{}',   -- shared agent memory (research, script, storyboard...)
    budget_usd    REAL NOT NULL,
    blocker_json  TEXT,                         -- what the user must provide (credentials, rights, budget)
    output_asset_id TEXT REFERENCES assets(id) ON DELETE SET NULL,
    quality_json  TEXT NOT NULL DEFAULT '{}',
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    finished_at   TEXT
);
CREATE INDEX IF NOT EXISTS idx_productions_owner ON productions(owner_id, created_at DESC);

-- DAG of agent tasks. Each runnable task is executed through the jobs queue.
CREATE TABLE IF NOT EXISTS production_tasks (
    id            TEXT PRIMARY KEY,
    production_id TEXT NOT NULL REFERENCES productions(id) ON DELETE CASCADE,
    key           TEXT NOT NULL,                -- e.g. 'research', 'scene:3:visuals'
    agent         TEXT NOT NULL,
    scene         INTEGER,
    deps_json     TEXT NOT NULL DEFAULT '[]',   -- list of task keys
    status        TEXT NOT NULL DEFAULT 'pending'
                  CHECK (status IN ('pending','queued','running','done','failed','skipped','cancelled','blocked')),
    input_json    TEXT NOT NULL DEFAULT '{}',
    output_json   TEXT NOT NULL DEFAULT '{}',
    cache_key     TEXT,
    attempts      INTEGER NOT NULL DEFAULT 0,
    job_id        TEXT,
    error         TEXT,
    cost_usd      REAL NOT NULL DEFAULT 0,
    started_at    TEXT,
    finished_at   TEXT,
    UNIQUE(production_id, key)
);
CREATE INDEX IF NOT EXISTS idx_ptasks_prod ON production_tasks(production_id, status);

-- Global, persistent media library shared across productions of the same owner.
CREATE TABLE IF NOT EXISTS library_assets (
    id             TEXT PRIMARY KEY,
    owner_id       TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind           TEXT NOT NULL,      -- video,image,music,sfx,model3d,texture,character,set,animation,template,map,voice
    storage_key    TEXT NOT NULL,
    filename       TEXT NOT NULL,
    provider       TEXT NOT NULL,      -- wikimedia, pexels, pixabay, internet_archive, envato, openai_image, runway, motion_engine, ...
    provider_asset_id TEXT,
    source_url     TEXT,
    license        TEXT NOT NULL,      -- normalised id: cc0, pd, cc-by-4.0, cc-by-sa-4.0, pexels, pixabay, envato_elements, generated, internal
    license_url    TEXT,
    attribution    TEXT,
    commercial_ok  INTEGER NOT NULL DEFAULT 1,
    requires_attribution INTEGER NOT NULL DEFAULT 0,
    project_scope  TEXT NOT NULL DEFAULT '[]', -- [] = any project of owner; otherwise allowed project ids (e.g. Envato per-project licences)
    tags           TEXT NOT NULL DEFAULT '',
    description    TEXT NOT NULL DEFAULT '',
    era            TEXT,
    location       TEXT,
    style          TEXT,
    width          INTEGER,
    height         INTEGER,
    duration_s     REAL,
    quality_class  TEXT,
    acquisition_cost_usd REAL NOT NULL DEFAULT 0,
    sha256         TEXT NOT NULL DEFAULT '',
    phash          TEXT,               -- perceptual hash (64-bit dHash hex) for near-duplicate detection
    usage_count    INTEGER NOT NULL DEFAULT 0,
    created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_library_owner ON library_assets(owner_id, kind);
CREATE INDEX IF NOT EXISTS idx_library_sha ON library_assets(owner_id, sha256);

CREATE TABLE IF NOT EXISTS library_usage (
    id            TEXT PRIMARY KEY,
    library_asset_id TEXT NOT NULL REFERENCES library_assets(id) ON DELETE CASCADE,
    production_id TEXT REFERENCES productions(id) ON DELETE SET NULL,
    project_id    TEXT,
    scene         INTEGER,
    in_s          REAL,
    out_s         REAL,
    saved_usd     REAL NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL
);

-- Assets the system wants but cannot download automatically (e.g. Envato Elements).
CREATE TABLE IF NOT EXISTS acquisition_queue (
    id            TEXT PRIMARY KEY,
    owner_id      TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    production_id TEXT REFERENCES productions(id) ON DELETE SET NULL,
    scene         INTEGER,
    provider      TEXT NOT NULL,
    query         TEXT NOT NULL,
    reason        TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','imported','dismissed')),
    library_asset_id TEXT REFERENCES library_assets(id) ON DELETE SET NULL,
    created_at    TEXT NOT NULL
);

ALTER TABLE cost_entries ADD COLUMN production_id TEXT;
ALTER TABLE cost_entries ADD COLUMN agent TEXT;
ALTER TABLE cost_entries ADD COLUMN provider TEXT;
ALTER TABLE cost_entries ADD COLUMN scene INTEGER;
ALTER TABLE cost_entries ADD COLUMN tokens_in INTEGER;
ALTER TABLE cost_entries ADD COLUMN tokens_out INTEGER;
