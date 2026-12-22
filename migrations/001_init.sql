CREATE TABLE IF NOT EXISTS fd_profile (
 tenant TEXT PRIMARY KEY, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fd_permits (
 tenant TEXT NOT NULL, host TEXT NOT NULL, org TEXT NOT NULL,
 purpose TEXT NOT NULL, evidence TEXT NOT NULL, expires TEXT NOT NULL,
 enabled INTEGER NOT NULL, PRIMARY KEY (tenant,host,purpose)
);
CREATE TABLE IF NOT EXISTS fd_campaign (
 tenant TEXT NOT NULL, id TEXT NOT NULL, created TEXT NOT NULL,
 payload TEXT NOT NULL, input_rows TEXT NOT NULL, approved INTEGER NOT NULL DEFAULT 0, mode TEXT NOT NULL DEFAULT 'simulation',
 PRIMARY KEY (tenant,id)
);
CREATE TABLE IF NOT EXISTS fd_attempt (
 tenant TEXT NOT NULL, org TEXT NOT NULL, purpose TEXT NOT NULL,
 campaign TEXT NOT NULL, run_row INTEGER NOT NULL, state TEXT NOT NULL,
 reason TEXT NOT NULL, receipt TEXT NOT NULL, updated TEXT NOT NULL,
 PRIMARY KEY (tenant,org,purpose)
);
CREATE TABLE IF NOT EXISTS fd_result (
 tenant TEXT NOT NULL, campaign TEXT NOT NULL, run_row INTEGER NOT NULL,
 state TEXT NOT NULL, reason TEXT NOT NULL, updated TEXT NOT NULL,
 PRIMARY KEY (tenant,campaign,run_row)
);
CREATE TABLE IF NOT EXISTS fd_live_day (
 tenant TEXT NOT NULL, day TEXT NOT NULL, calls INTEGER NOT NULL,
 PRIMARY KEY (tenant,day)
);
CREATE TABLE IF NOT EXISTS fd_ai_day (
 tenant TEXT NOT NULL, day TEXT NOT NULL, calls INTEGER NOT NULL,
 PRIMARY KEY (tenant,day)
);
CREATE TABLE IF NOT EXISTS fd_decision_cache (
 tenant TEXT NOT NULL, model TEXT NOT NULL, schema_id TEXT NOT NULL,
 PRIMARY KEY (tenant,model,schema_id)
);
