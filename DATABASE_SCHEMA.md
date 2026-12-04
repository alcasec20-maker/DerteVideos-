# Esquema de base de datos

La Fase 1 usa SQLite (`backend/dertevideos/migrations/001_init.sql`). El diseño es compatible con PostgreSQL, que es el destino en la nube. La versión para Postgres cambia `TEXT` → `uuid`/`timestamptz`/`jsonb` y añade índices GIN.

## Entidades

```
users 1─* projects 1─* assets ─* asset_licenses
                   1─* timelines (versionado inmutable)
                   1─* blueprints
                   1─* jobs ─1 renders ─1 assets(output)
                   1─* cost_entries
users 1─* notifications · provider_credentials · style_profiles
audit_log (append-only)
```

| Tabla | Propósito | Claves |
|---|---|---|
| `users` | Cuentas. `deleted_at` permite el borrado lógico y la anonimización | email único |
| `projects` | Modo (supervisado/autónomo), modo de calidad, `budget_usd`, ajustes | índice (owner, updated_at) |
| `assets` | Originales, renders, proxies, TTS. Metadatos de ffprobe, `quality_class`, análisis (planos, silencios) | índice (project, created_at) |
| `asset_licenses` | **Registro de licencias**: proveedor, ID externo, URL, tipo y estado de la licencia, atribución. Se conserva aunque se borre el asset | |
| `timelines` | Una fila por versión (`UNIQUE(project_id, version)`) con el JSON completo y su autor (user/ai) | |
| `blueprints` | Instrucción original, planificador usado, plan de 20 secciones, coste estimado, estado (proposed/approved/rejected/executed) | |
| `jobs` | Cola: tipo, estado, prioridad, payload/resultado, progreso, etapa, intentos, `run_after`, lease | índice de reclamación (status, run_after, priority, created_at) |
| `renders` | Versión de timeline renderizada, preset, asset de salida, informe de calidad y de QC | |
| `cost_entries` | Estimaciones y costes reales por categoría y trabajo | |
| `notifications` | Avisos in-app (render listo, trabajo fallido) | |
| `provider_credentials` | Tokens OAuth **cifrados**, scopes, caducidad, estado (connected/expired/revoked) | `UNIQUE(user_id, provider)` |
| `audit_log` | Acciones sensibles con IP | |
| `style_profiles` | Estilos reutilizables («mi estilo documental»). Esquema listo; la lógica llega en la Fase 6 | `UNIQUE(user_id, name)` |

## DDL para PostgreSQL (tablas principales)

```sql
CREATE TABLE users (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email citext NOT NULL UNIQUE,
  password_hash text NOT NULL,
  display_name text NOT NULL DEFAULT '',
  role text NOT NULL DEFAULT 'user' CHECK (role IN ('user','admin')),
  created_at timestamptz NOT NULL DEFAULT now(),
  deleted_at timestamptz
);

CREATE TABLE projects (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name text NOT NULL,
  status text NOT NULL DEFAULT 'draft',
  mode text NOT NULL DEFAULT 'supervised' CHECK (mode IN ('supervised','autonomous')),
  quality_mode text NOT NULL DEFAULT 'balanced',
  budget_usd numeric(10,4) NOT NULL DEFAULT 5,
  settings jsonb NOT NULL DEFAULT '{}',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE jobs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  project_id uuid REFERENCES projects(id) ON DELETE CASCADE,
  owner_id uuid REFERENCES users(id) ON DELETE CASCADE,
  type text NOT NULL,
  status text NOT NULL DEFAULT 'queued',
  priority int NOT NULL DEFAULT 0,
  payload jsonb NOT NULL DEFAULT '{}',
  result jsonb NOT NULL DEFAULT '{}',
  progress real NOT NULL DEFAULT 0,
  stage text NOT NULL DEFAULT '',
  attempts int NOT NULL DEFAULT 0,
  max_attempts int NOT NULL DEFAULT 3,
  error text,
  run_after timestamptz NOT NULL DEFAULT now(),
  locked_by text, locked_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), started_at timestamptz, finished_at timestamptz
);
CREATE INDEX jobs_claim ON jobs (priority DESC, created_at) WHERE status = 'queued';

-- Reclamación en Postgres:
-- UPDATE jobs SET status='running', locked_by=$1, locked_at=now(), attempts=attempts+1
-- WHERE id = (SELECT id FROM jobs WHERE status='queued' AND run_after<=now()
--             ORDER BY priority DESC, created_at FOR UPDATE SKIP LOCKED LIMIT 1)
-- RETURNING *;
```

El resto de tablas siguen el mismo patrón que `001_init.sql`, con `jsonb` en lugar de `*_json`. Para el multiusuario en Supabase se añadirán políticas RLS por `owner_id`.
