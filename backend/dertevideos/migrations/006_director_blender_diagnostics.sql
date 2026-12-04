-- Provider connection status, process diagnostics, Anthropic Managed Agent director, Blender jobs.
-- Additive only.

CREATE TABLE IF NOT EXISTS provider_checks (
  user_id TEXT NOT NULL,
  provider TEXT NOT NULL,
  status TEXT NOT NULL,          -- ok | not_configured | invalid_key | insufficient_credit | rate_limited | connection_error | error
  detail_json TEXT NOT NULL DEFAULT '{}',
  checked_at TEXT NOT NULL,
  PRIMARY KEY (user_id, provider)
);

-- Every API and worker process reports what it sees (never secret values).
CREATE TABLE IF NOT EXISTS process_status (
  process_id TEXT PRIMARY KEY,
  role TEXT NOT NULL,            -- api | worker
  host TEXT NOT NULL,
  pid INTEGER NOT NULL,
  started_at TEXT NOT NULL,
  seen_at TEXT NOT NULL,
  info_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS app_settings (
  user_id TEXT NOT NULL,
  key TEXT NOT NULL,
  value TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (user_id, key)
);

-- Anthropic Managed Agents director sessions (one per production) and processed events.
CREATE TABLE IF NOT EXISTS director_sessions (
  production_id TEXT PRIMARY KEY REFERENCES productions(id) ON DELETE CASCADE,
  owner_id TEXT NOT NULL,
  agent_id TEXT NOT NULL,
  agent_version INTEGER,
  environment_id TEXT NOT NULL,
  session_id TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'idle',
  turns INTEGER NOT NULL DEFAULT 0,
  list_cost_usd REAL NOT NULL DEFAULT 0,
  last_error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS director_events (
  event_id TEXT PRIMARY KEY,
  production_id TEXT NOT NULL,
  type TEXT NOT NULL,
  handled INTEGER NOT NULL DEFAULT 0,
  summary TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_director_events_prod ON director_events(production_id, created_at);
