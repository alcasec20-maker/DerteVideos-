-- Derte Intelligence: market analysis, audience prediction, calibration, YouTube follow-up.
-- Additive only (no data loss).

CREATE TABLE IF NOT EXISTS intel_settings (
  user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  channel_mode TEXT NOT NULL DEFAULT 'nuevo',          -- nuevo | consolidado
  channel_id TEXT,                                      -- public YouTube channel id (optional)
  subscribers INTEGER,                                  -- manual value when not connected
  monetized INTEGER NOT NULL DEFAULT 0,
  language TEXT NOT NULL DEFAULT 'es',
  region TEXT NOT NULL DEFAULT 'ES',
  weights_json TEXT NOT NULL DEFAULT '{}',
  rpm_json TEXT NOT NULL DEFAULT '{}',
  analysis_eur REAL NOT NULL DEFAULT 1.0,               -- independent budget per market analysis
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS market_analyses (
  id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  production_id TEXT REFERENCES productions(id) ON DELETE SET NULL,
  round INTEGER NOT NULL DEFAULT 1,
  idea TEXT NOT NULL,
  status TEXT NOT NULL,                                 -- running | done | failed
  context_json TEXT NOT NULL DEFAULT '{}',              -- channel context + settings snapshot
  data_json TEXT NOT NULL DEFAULT '{}',                 -- raw evidence (comparables, demand series, sources)
  report_json TEXT NOT NULL DEFAULT '{}',               -- score, prediction, economics, strategy
  score REAL,
  recommendation TEXT,
  confidence REAL,
  model_version TEXT,
  cost_usd REAL NOT NULL DEFAULT 0,
  decision TEXT,                                        -- approved | modified | rejected
  created_at TEXT NOT NULL,
  finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_ma_owner ON market_analyses(owner_id, created_at);
CREATE INDEX IF NOT EXISTS idx_ma_prod ON market_analyses(production_id);

-- Cached external lookups (YouTube Data API, Wikimedia) to save quota and avoid duplicate work.
CREATE TABLE IF NOT EXISTS market_cache (
  key TEXT PRIMARY KEY,
  source TEXT NOT NULL,
  data_json TEXT NOT NULL,
  fetched_at TEXT NOT NULL,
  expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS api_quota (
  source TEXT NOT NULL,
  day TEXT NOT NULL,
  units INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (source, day)
);

-- One row per (analysis, horizon): the three scenarios that were predicted.
CREATE TABLE IF NOT EXISTS predictions (
  id TEXT PRIMARY KEY,
  analysis_id TEXT NOT NULL REFERENCES market_analyses(id) ON DELETE CASCADE,
  production_id TEXT REFERENCES productions(id) ON DELETE SET NULL,
  owner_id TEXT NOT NULL,
  horizon_days INTEGER NOT NULL,
  pessimistic REAL NOT NULL,
  intermediate REAL NOT NULL,
  optimistic REAL NOT NULL,
  calibration_factor REAL NOT NULL DEFAULT 1.0,
  model_version TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pred_prod ON predictions(production_id, horizon_days);

-- Published video linked to a production, and the measured results at each horizon.
CREATE TABLE IF NOT EXISTS published_videos (
  production_id TEXT PRIMARY KEY REFERENCES productions(id) ON DELETE CASCADE,
  owner_id TEXT NOT NULL,
  youtube_video_id TEXT NOT NULL,
  published_at TEXT,
  channel_id TEXT,
  title TEXT,
  linked_at TEXT NOT NULL,
  next_check_at TEXT,
  last_error TEXT
);

CREATE TABLE IF NOT EXISTS video_outcomes (
  id TEXT PRIMARY KEY,
  production_id TEXT NOT NULL REFERENCES productions(id) ON DELETE CASCADE,
  owner_id TEXT NOT NULL,
  youtube_video_id TEXT NOT NULL,
  horizon_days INTEGER,                                 -- nearest standard horizon reached (NULL = intermediate snapshot)
  age_days REAL NOT NULL,
  views INTEGER,
  likes INTEGER,
  comments INTEGER,
  analytics_json TEXT NOT NULL DEFAULT '{}',            -- YouTube Analytics metrics when authorised
  source TEXT NOT NULL,                                 -- youtube_data_api | youtube_analytics
  fetched_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_vo_prod ON video_outcomes(production_id, fetched_at);

-- OAuth state for the YouTube Analytics connection (refresh token is Fernet-encrypted in provider_credentials).
CREATE TABLE IF NOT EXISTS oauth_states (
  state TEXT PRIMARY KEY,
  user_id TEXT NOT NULL,
  created_at TEXT NOT NULL
);
