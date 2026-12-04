-- DerteVideos — initial schema (SQLite dialect, Postgres-compatible design).
-- See DATABASE_SCHEMA.md for the Postgres DDL used in the cloud deployment.

CREATE TABLE IF NOT EXISTS users (
    id            TEXT PRIMARY KEY,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    display_name  TEXT NOT NULL DEFAULT '',
    role          TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user','admin')),
    created_at    TEXT NOT NULL,
    deleted_at    TEXT
);

CREATE TABLE IF NOT EXISTS projects (
    id             TEXT PRIMARY KEY,
    owner_id       TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name           TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'draft',
    mode           TEXT NOT NULL DEFAULT 'supervised' CHECK (mode IN ('supervised','autonomous')),
    quality_mode   TEXT NOT NULL DEFAULT 'balanced' CHECK (quality_mode IN ('economy','balanced','professional','maximum')),
    budget_usd     REAL NOT NULL DEFAULT 5.0,
    settings_json  TEXT NOT NULL DEFAULT '{}',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_projects_owner ON projects(owner_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS assets (
    id            TEXT PRIMARY KEY,
    project_id    TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    kind          TEXT NOT NULL CHECK (kind IN ('video','audio','image','subtitle','other')),
    origin        TEXT NOT NULL DEFAULT 'upload' CHECK (origin IN ('upload','render','generated','stock','tts','proxy','thumbnail')),
    filename      TEXT NOT NULL,
    storage_key   TEXT NOT NULL,
    mime          TEXT NOT NULL DEFAULT '',
    size_bytes    INTEGER NOT NULL DEFAULT 0,
    sha256        TEXT NOT NULL DEFAULT '',
    duration_s    REAL,
    width         INTEGER,
    height        INTEGER,
    fps           REAL,
    has_audio     INTEGER NOT NULL DEFAULT 0,
    quality_class TEXT,
    probe_json    TEXT NOT NULL DEFAULT '{}',
    analysis_json TEXT NOT NULL DEFAULT '{}',
    proxy_key     TEXT,
    thumb_key     TEXT,
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_assets_project ON assets(project_id, created_at);

-- Licensing ledger: one row per source asset, kept even if the asset file is deleted.
CREATE TABLE IF NOT EXISTS asset_licenses (
    id            TEXT PRIMARY KEY,
    asset_id      TEXT REFERENCES assets(id) ON DELETE SET NULL,
    project_id    TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    provider      TEXT NOT NULL,           -- 'user_upload', 'envato', 'pexels', ...
    provider_asset_id TEXT,
    source_url    TEXT,
    license_type  TEXT NOT NULL,           -- 'user_owned', 'envato_elements_lifetime_commercial', ...
    license_status TEXT NOT NULL DEFAULT 'declared' CHECK (license_status IN ('declared','verified','expired','unknown')),
    attribution   TEXT,
    notes         TEXT,
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS timelines (
    id          TEXT PRIMARY KEY,
    project_id  TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    version     INTEGER NOT NULL,
    data_json   TEXT NOT NULL,
    author      TEXT NOT NULL DEFAULT 'user', -- 'user' | 'ai'
    note        TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    UNIQUE(project_id, version)
);

CREATE TABLE IF NOT EXISTS blueprints (
    id           TEXT PRIMARY KEY,
    project_id   TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    command      TEXT NOT NULL,
    planner      TEXT NOT NULL,               -- 'rules' | 'claude'
    status       TEXT NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed','approved','rejected','executed')),
    data_json    TEXT NOT NULL,
    cost_json    TEXT NOT NULL DEFAULT '{}',
    created_at   TEXT NOT NULL,
    decided_at   TEXT
);

CREATE TABLE IF NOT EXISTS jobs (
    id            TEXT PRIMARY KEY,
    project_id    TEXT REFERENCES projects(id) ON DELETE CASCADE,
    owner_id      TEXT REFERENCES users(id) ON DELETE CASCADE,
    type          TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','succeeded','failed','cancelled')),
    priority      INTEGER NOT NULL DEFAULT 0,
    payload_json  TEXT NOT NULL DEFAULT '{}',
    result_json   TEXT NOT NULL DEFAULT '{}',
    progress      REAL NOT NULL DEFAULT 0,
    stage         TEXT NOT NULL DEFAULT '',
    attempts      INTEGER NOT NULL DEFAULT 0,
    max_attempts  INTEGER NOT NULL DEFAULT 3,
    error         TEXT,
    run_after     TEXT NOT NULL,
    locked_by     TEXT,
    locked_at     TEXT,
    created_at    TEXT NOT NULL,
    started_at    TEXT,
    finished_at   TEXT
);
CREATE INDEX IF NOT EXISTS idx_jobs_claim ON jobs(status, run_after, priority DESC, created_at);
CREATE INDEX IF NOT EXISTS idx_jobs_project ON jobs(project_id, created_at DESC);

CREATE TABLE IF NOT EXISTS renders (
    id             TEXT PRIMARY KEY,
    project_id     TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    job_id         TEXT REFERENCES jobs(id) ON DELETE SET NULL,
    timeline_version INTEGER NOT NULL,
    preset         TEXT NOT NULL,
    output_asset_id TEXT REFERENCES assets(id) ON DELETE SET NULL,
    quality_report_json TEXT NOT NULL DEFAULT '{}',
    qc_report_json TEXT NOT NULL DEFAULT '{}',
    created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cost_entries (
    id          TEXT PRIMARY KEY,
    project_id  TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    job_id      TEXT REFERENCES jobs(id) ON DELETE SET NULL,
    category    TEXT NOT NULL,   -- 'llm','tts','render_cpu','storage',...
    kind        TEXT NOT NULL CHECK (kind IN ('estimate','actual')),
    amount_usd  REAL NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id         TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL,
    title      TEXT NOT NULL,
    body       TEXT NOT NULL DEFAULT '',
    link       TEXT,
    read_at    TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id, created_at DESC);

-- Encrypted third-party credentials (OAuth tokens). Never passwords.
CREATE TABLE IF NOT EXISTS provider_credentials (
    id              TEXT PRIMARY KEY,
    user_id         TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider        TEXT NOT NULL,
    scopes          TEXT NOT NULL DEFAULT '',
    token_ciphertext TEXT NOT NULL,
    expires_at      TEXT,
    status          TEXT NOT NULL DEFAULT 'connected' CHECK (status IN ('connected','expired','revoked')),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    UNIQUE(user_id, provider)
);

CREATE TABLE IF NOT EXISTS audit_log (
    id         TEXT PRIMARY KEY,
    user_id    TEXT,
    action     TEXT NOT NULL,
    target     TEXT,
    ip         TEXT,
    detail_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS style_profiles (
    id         TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name       TEXT NOT NULL,
    data_json  TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(user_id, name)
);
