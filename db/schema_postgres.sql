-- Postgres (Supabase) schema. Mirrors db/schema.sql for sessions, plus the Yahoo
-- data cache that lives in parquet files when running locally. Applied on every
-- cold start, so every statement must be safe to repeat.

CREATE TABLE IF NOT EXISTS oauth_states (
    state TEXT PRIMARY KEY,
    expires_at DOUBLE PRECISION
);

CREATE TABLE IF NOT EXISTS user_sessions (
    session_id TEXT PRIMARY KEY,
    access_token TEXT,
    refresh_token TEXT,
    expires_at DOUBLE PRECISION,
    created_at DOUBLE PRECISION,
    league_key TEXT
);

-- One row per cached item: scope is a league key or "_shared"; payload is the
-- parquet bytes, or NULL for a bookkeeping mark (see data/cache.py mark()).
CREATE TABLE IF NOT EXISTS cache_entries (
    scope TEXT NOT NULL,
    data_type TEXT NOT NULL,
    payload BYTEA,
    updated_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (scope, data_type)
);

-- The app's own server code is the only client; Supabase's public API roles get
-- nothing. Row level security with no policies blocks them.
ALTER TABLE oauth_states ENABLE ROW LEVEL SECURITY;
ALTER TABLE user_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE cache_entries ENABLE ROW LEVEL SECURITY;
