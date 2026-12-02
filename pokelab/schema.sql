PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;

CREATE TABLE IF NOT EXISTS runs (
  run_id        TEXT PRIMARY KEY,
  run_name      TEXT, started_at TEXT, finished_at TEXT,
  battle_format TEXT, my_engine TEXT, opp_engine TEXT,
  my_team_id    TEXT, my_team_name TEXT,
  config_hash   TEXT, config_json TEXT, git_sha TEXT, notes TEXT,
  status        TEXT DEFAULT 'running'
);

CREATE TABLE IF NOT EXISTS matchups (
  run_id TEXT, matchup_id TEXT, opp_team_id TEXT, opp_team_name TEXT,
  target_battles INTEGER, is_holdout INTEGER DEFAULT 0,
  PRIMARY KEY (run_id, matchup_id)
);

CREATE TABLE IF NOT EXISTS battles (
  battle_id  TEXT PRIMARY KEY,
  run_id     TEXT, matchup_id TEXT,
  won        INTEGER, turns INTEGER,
  my_remaining INTEGER, opp_remaining INTEGER,
  my_lead    TEXT, opp_lead TEXT,
  end_reason TEXT, seed TEXT,
  duration_s REAL, replay_path TEXT, log_path TEXT,
  my_username TEXT, created_at TEXT,
  ingested   INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS mon_battle (
  battle_id TEXT, side TEXT, species TEXT, slot INTEGER,
  brought INTEGER, turns_active INTEGER, switch_ins INTEGER,
  dmg_dealt_pct REAL, dmg_taken_pct REAL,
  kos INTEGER, fainted INTEGER, faint_turn INTEGER,
  fainted_to_species TEXT, fainted_to_move TEXT,
  hp_left_pct REAL, status_turns INTEGER, terastallized INTEGER,
  PRIMARY KEY (battle_id, side, species)
);

CREATE TABLE IF NOT EXISTS work (
  run_id TEXT, matchup_id TEXT, shard INTEGER,
  target INTEGER, completed INTEGER DEFAULT 0,
  status TEXT DEFAULT 'pending',
  attempts INTEGER DEFAULT 0, last_error TEXT,
  PRIMARY KEY (run_id, matchup_id, shard)
);

CREATE TABLE IF NOT EXISTS opt_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT, sweep INTEGER, mon TEXT, change TEXT,
  new_wr REAL, new_n INTEGER, inc_wr REAL, inc_n INTEGER,
  accepted INTEGER, created_at TEXT
);

CREATE INDEX IF NOT EXISTS ix_battles_run ON battles(run_id, matchup_id);
CREATE INDEX IF NOT EXISTS ix_mon_battle ON mon_battle(battle_id, side);
CREATE INDEX IF NOT EXISTS ix_battles_ingested ON battles(ingested);

CREATE TABLE IF NOT EXISTS seat_map (
  username TEXT PRIMARY KEY,
  run_id TEXT, matchup_id TEXT, shard INTEGER,
  is_me INTEGER, created_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_seatmap_run ON seat_map(run_id);

-- v2 Phase 0 -------------------------------------------------------------
-- Measured throughput per engine pairing on THIS machine (pokelab calibrate).
CREATE TABLE IF NOT EXISTS calibration (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  my_engine TEXT, opp_engine TEXT, battle_format TEXT,
  workers INTEGER, battles INTEGER, seconds REAL,
  sec_per_battle REAL,              -- wall seconds per battle per worker
  battles_per_hour REAL,            -- with `workers` in parallel
  rss_my_mb REAL, rss_opp_mb REAL,  -- peak resident memory per seat process
  rss_total_mb REAL,                -- peak sum over all seat processes
  host TEXT, ps_commit TEXT, engine_detail TEXT, measured_at TEXT
);

-- Which mechanics each engine actually uses, observed in real battles.
CREATE TABLE IF NOT EXISTS capabilities (
  engine TEXT, engine_detail TEXT, battle_format TEXT, mechanic TEXT,
  status TEXT,          -- used | not_used | crashed | unsupported | n/a
  battles INTEGER, uses INTEGER, note TEXT, probed_at TEXT, ps_commit TEXT,
  PRIMARY KEY (engine, battle_format, mechanic)
);

-- Cache of simulator answers (formats, mechanics), keyed by Showdown commit.
CREATE TABLE IF NOT EXISTS format_cache (
  ps_commit TEXT, format TEXT, info_json TEXT,
  PRIMARY KEY (ps_commit, format)
);

-- v2 Phase 1 ----------------------------------------------------------------
CREATE TABLE IF NOT EXISTS fields (
  field_id TEXT PRIMARY KEY, format TEXT, created_at TEXT,
  shares_json TEXT, share_source TEXT, meta_json TEXT
);
CREATE TABLE IF NOT EXISTS field_teams (
  field_id TEXT, idx INTEGER, team_id TEXT, name TEXT, source TEXT, author TEXT,
  archetype TEXT, weight REAL, holdout INTEGER, path TEXT,
  PRIMARY KEY (field_id, idx)
);

-- v2 Phase 2: sessions ------------------------------------------------------
CREATE TABLE IF NOT EXISTS sessions (
  session_id TEXT PRIMARY KEY, mode TEXT, name TEXT, status TEXT,
  created_at TEXT, updated_at TEXT,
  format TEXT, field_id TEXT, usage_key TEXT, ps_commit TEXT, git_sha TEXT,
  my_engine TEXT, opp_engine TEXT, engine_detail TEXT,
  config_json TEXT, config_hash TEXT,
  budget_s REAL, budget_battles INTEGER, used_s REAL DEFAULT 0, used_battles INTEGER DEFAULT 0,
  rng_state TEXT, state_json TEXT, epoch INTEGER DEFAULT 0,
  original_key TEXT, champion_key TEXT, parent_session TEXT
);
-- Every team version ever evaluated, with lineage (which change produced it).
CREATE TABLE IF NOT EXISTS session_candidates (
  session_id TEXT, key TEXT, export TEXT, parent_key TEXT, change TEXT,
  slot INTEGER, created_at TEXT, status TEXT,
  PRIMARY KEY (session_id, key)
);
-- Planned units of work. Persisted BEFORE they run, so a killed process
-- resumes the same plan. Completed counts are derived from battles.job_id.
CREATE TABLE IF NOT EXISTS session_jobs (
  job_id TEXT PRIMARY KEY, session_id TEXT, step INTEGER, epoch INTEGER,
  purpose TEXT, candidate_key TEXT, matchup_id TEXT, target INTEGER,
  pair_group TEXT, status TEXT, created_at TEXT, error TEXT
);
CREATE INDEX IF NOT EXISTS ix_sjobs ON session_jobs(session_id, status);
CREATE TABLE IF NOT EXISTS session_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, at TEXT, kind TEXT,
  payload_json TEXT
);
