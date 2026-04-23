
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS sources (
  id INTEGER PRIMARY KEY,
  code TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  base_url TEXT,
  source_kind TEXT NOT NULL,   -- official / api / meta / guide / supplement
  default_ttl_minutes INTEGER,
  notes TEXT
);

CREATE TABLE IF NOT EXISTS raw_documents (
  id INTEGER PRIMARY KEY,
  source_id INTEGER NOT NULL,
  source_key TEXT NOT NULL,
  url TEXT NOT NULL,
  content_type TEXT,
  fetched_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  source_last_updated_at TEXT,
  parser_version TEXT,
  body TEXT NOT NULL,
  FOREIGN KEY (source_id) REFERENCES sources(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_raw_documents_source_key
  ON raw_documents(source_id, source_key, fetched_at DESC);

CREATE TABLE IF NOT EXISTS official_facts (
  id INTEGER PRIMARY KEY,
  fact_key TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL,
  fact_text TEXT NOT NULL,
  source_url TEXT NOT NULL,
  verified_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS types (
  id INTEGER PRIMARY KEY,
  slug TEXT NOT NULL UNIQUE,
  name_ja TEXT NOT NULL,
  name_en TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS type_relations (
  attacking_type TEXT NOT NULL,
  defending_type TEXT NOT NULL,
  multiplier REAL NOT NULL,
  PRIMARY KEY (attacking_type, defending_type)
);

CREATE TABLE IF NOT EXISTS pokemon_forms (
  id INTEGER PRIMARY KEY,
  national_dex_no INTEGER,
  species_slug TEXT NOT NULL,
  form_slug TEXT NOT NULL DEFAULT '',
  name_ja TEXT NOT NULL,
  name_en TEXT NOT NULL,
  type1 TEXT NOT NULL,
  type2 TEXT,
  base_hp INTEGER,
  base_atk INTEGER,
  base_def INTEGER,
  base_spa INTEGER,
  base_spd INTEGER,
  base_spe INTEGER,
  is_mega INTEGER NOT NULL DEFAULT 0,
  is_champions_available INTEGER NOT NULL DEFAULT 0,
  pokeapi_id INTEGER,
  showdown_id TEXT,
  official_page_url TEXT,
  source_url TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(species_slug, form_slug)
);

CREATE INDEX IF NOT EXISTS idx_pokemon_forms_name_en ON pokemon_forms(name_en);
CREATE INDEX IF NOT EXISTS idx_pokemon_forms_name_ja ON pokemon_forms(name_ja);
CREATE INDEX IF NOT EXISTS idx_pokemon_forms_types ON pokemon_forms(type1, type2);

CREATE TABLE IF NOT EXISTS pokemon_aliases (
  id INTEGER PRIMARY KEY,
  pokemon_form_id INTEGER NOT NULL,
  alias_text TEXT NOT NULL,
  alias_normalized TEXT NOT NULL,
  alias_source TEXT NOT NULL,       -- pokeapi / pikalytics / game8 / manual
  UNIQUE (pokemon_form_id, alias_normalized, alias_source),
  FOREIGN KEY (pokemon_form_id) REFERENCES pokemon_forms(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_pokemon_aliases_norm ON pokemon_aliases(alias_normalized);

CREATE TABLE IF NOT EXISTS abilities (
  id INTEGER PRIMARY KEY,
  slug TEXT NOT NULL UNIQUE,
  name_ja TEXT NOT NULL,
  name_en TEXT NOT NULL,
  short_effect TEXT,
  full_effect TEXT,
  pokeapi_id INTEGER,
  showdown_id TEXT,
  source_url TEXT
);

CREATE TABLE IF NOT EXISTS pokemon_abilities (
  pokemon_form_id INTEGER NOT NULL,
  ability_id INTEGER NOT NULL,
  slot TEXT NOT NULL,                -- ability1 / ability2 / hidden / special
  PRIMARY KEY (pokemon_form_id, ability_id, slot),
  FOREIGN KEY (pokemon_form_id) REFERENCES pokemon_forms(id) ON DELETE CASCADE,
  FOREIGN KEY (ability_id) REFERENCES abilities(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS moves (
  id INTEGER PRIMARY KEY,
  slug TEXT NOT NULL UNIQUE,
  name_ja TEXT NOT NULL,
  name_en TEXT NOT NULL,
  move_type TEXT NOT NULL,
  category TEXT NOT NULL,            -- physical / special / status / unknown
  power INTEGER,
  accuracy INTEGER,
  pp INTEGER,
  priority INTEGER DEFAULT 0,
  target TEXT,
  short_effect TEXT,
  full_effect TEXT,
  pokeapi_id INTEGER,
  showdown_id TEXT,
  source_url TEXT
);

CREATE INDEX IF NOT EXISTS idx_moves_name_en ON moves(name_en);
CREATE INDEX IF NOT EXISTS idx_moves_name_ja ON moves(name_ja);
CREATE INDEX IF NOT EXISTS idx_moves_type_category ON moves(move_type, category);

CREATE TABLE IF NOT EXISTS items (
  id INTEGER PRIMARY KEY,
  slug TEXT NOT NULL UNIQUE,
  name_ja TEXT NOT NULL,
  name_en TEXT NOT NULL,
  item_kind TEXT,
  short_effect TEXT,
  full_effect TEXT,
  vp_cost INTEGER,
  acquisition_method TEXT,
  pokeapi_id INTEGER,
  source_url TEXT
);

CREATE INDEX IF NOT EXISTS idx_items_name_en ON items(name_en);

CREATE TABLE IF NOT EXISTS pokemon_move_pool (
  pokemon_form_id INTEGER NOT NULL,
  move_id INTEGER NOT NULL,
  learn_method TEXT,
  source_game TEXT,
  source_version_group TEXT NOT NULL DEFAULT '',
  champions_usable INTEGER,
  notes TEXT,
  PRIMARY KEY (pokemon_form_id, move_id, source_version_group),
  FOREIGN KEY (pokemon_form_id) REFERENCES pokemon_forms(id) ON DELETE CASCADE,
  FOREIGN KEY (move_id) REFERENCES moves(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_move_pool_pokemon ON pokemon_move_pool(pokemon_form_id);
CREATE INDEX IF NOT EXISTS idx_move_pool_move ON pokemon_move_pool(move_id);

CREATE TABLE IF NOT EXISTS pokemon_weakness_profile (
  pokemon_form_id INTEGER NOT NULL,
  attacking_type TEXT NOT NULL,
  multiplier REAL NOT NULL,
  calc_basis TEXT NOT NULL DEFAULT 'typing_only',
  computed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (pokemon_form_id, attacking_type, calc_basis),
  FOREIGN KEY (pokemon_form_id) REFERENCES pokemon_forms(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_weakness_attack_mult
  ON pokemon_weakness_profile(attacking_type, multiplier DESC);

CREATE TABLE IF NOT EXISTS formats (
  id INTEGER PRIMARY KEY,
  code TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  battle_mode TEXT NOT NULL,         -- ranked / casual / private
  battle_type TEXT NOT NULL,         -- singles / doubles
  is_ranked INTEGER NOT NULL DEFAULT 0,
  is_active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS regulations (
  id INTEGER PRIMARY KEY,
  format_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  season_label TEXT,
  effective_from TEXT,
  effective_to TEXT,
  official_url TEXT,
  notes TEXT,
  FOREIGN KEY (format_id) REFERENCES formats(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS pokemon_regulation_eligibility (
  regulation_id INTEGER NOT NULL,
  pokemon_form_id INTEGER NOT NULL,
  is_legal INTEGER NOT NULL,
  legal_reason TEXT,
  source_url TEXT,
  verified_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (regulation_id, pokemon_form_id),
  FOREIGN KEY (regulation_id) REFERENCES regulations(id) ON DELETE CASCADE,
  FOREIGN KEY (pokemon_form_id) REFERENCES pokemon_forms(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS pokemon_acquisition (
  pokemon_form_id INTEGER PRIMARY KEY,
  can_visit_from_home INTEGER,
  can_return_to_home INTEGER,
  can_recruit_in_roster_ranch INTEGER,
  supports_trial_recruitment INTEGER,
  supports_permanent_recruitment INTEGER,
  notes TEXT,
  source_url TEXT,
  verified_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (pokemon_form_id) REFERENCES pokemon_forms(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS meta_snapshots (
  id INTEGER PRIMARY KEY,
  source_id INTEGER NOT NULL,
  source_format_code TEXT NOT NULL,
  data_label TEXT,
  observed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  source_last_updated_at TEXT,
  source_url TEXT,
  notes TEXT,
  FOREIGN KEY (source_id) REFERENCES sources(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_meta_snapshots_format_time
  ON meta_snapshots(source_format_code, observed_at DESC);

CREATE TABLE IF NOT EXISTS pokemon_usage (
  snapshot_id INTEGER NOT NULL,
  pokemon_form_id INTEGER NOT NULL,
  usage_pct REAL NOT NULL,
  rank INTEGER,
  PRIMARY KEY (snapshot_id, pokemon_form_id),
  FOREIGN KEY (snapshot_id) REFERENCES meta_snapshots(id) ON DELETE CASCADE,
  FOREIGN KEY (pokemon_form_id) REFERENCES pokemon_forms(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS pokemon_move_usage (
  snapshot_id INTEGER NOT NULL,
  pokemon_form_id INTEGER NOT NULL,
  move_id INTEGER NOT NULL,
  usage_pct REAL NOT NULL,
  rank INTEGER,
  PRIMARY KEY (snapshot_id, pokemon_form_id, move_id),
  FOREIGN KEY (snapshot_id) REFERENCES meta_snapshots(id) ON DELETE CASCADE,
  FOREIGN KEY (pokemon_form_id) REFERENCES pokemon_forms(id) ON DELETE CASCADE,
  FOREIGN KEY (move_id) REFERENCES moves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS pokemon_item_usage (
  snapshot_id INTEGER NOT NULL,
  pokemon_form_id INTEGER NOT NULL,
  item_id INTEGER NOT NULL,
  usage_pct REAL NOT NULL,
  rank INTEGER,
  PRIMARY KEY (snapshot_id, pokemon_form_id, item_id),
  FOREIGN KEY (snapshot_id) REFERENCES meta_snapshots(id) ON DELETE CASCADE,
  FOREIGN KEY (pokemon_form_id) REFERENCES pokemon_forms(id) ON DELETE CASCADE,
  FOREIGN KEY (item_id) REFERENCES items(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS pokemon_ability_usage (
  snapshot_id INTEGER NOT NULL,
  pokemon_form_id INTEGER NOT NULL,
  ability_id INTEGER NOT NULL,
  usage_pct REAL NOT NULL,
  rank INTEGER,
  PRIMARY KEY (snapshot_id, pokemon_form_id, ability_id),
  FOREIGN KEY (snapshot_id) REFERENCES meta_snapshots(id) ON DELETE CASCADE,
  FOREIGN KEY (pokemon_form_id) REFERENCES pokemon_forms(id) ON DELETE CASCADE,
  FOREIGN KEY (ability_id) REFERENCES abilities(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS pokemon_spread_usage (
  id INTEGER PRIMARY KEY,
  snapshot_id INTEGER NOT NULL,
  pokemon_form_id INTEGER NOT NULL,
  nature_text TEXT,
  ev_spread_text TEXT NOT NULL,
  usage_pct REAL,
  rank INTEGER,
  FOREIGN KEY (snapshot_id) REFERENCES meta_snapshots(id) ON DELETE CASCADE,
  FOREIGN KEY (pokemon_form_id) REFERENCES pokemon_forms(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_spread_usage_snapshot_pokemon
  ON pokemon_spread_usage(snapshot_id, pokemon_form_id, rank);

CREATE TABLE IF NOT EXISTS pokemon_teammates (
  snapshot_id INTEGER NOT NULL,
  pokemon_form_id INTEGER NOT NULL,
  teammate_pokemon_form_id INTEGER NOT NULL,
  usage_pct REAL,
  rank INTEGER,
  PRIMARY KEY (snapshot_id, pokemon_form_id, teammate_pokemon_form_id),
  FOREIGN KEY (snapshot_id) REFERENCES meta_snapshots(id) ON DELETE CASCADE,
  FOREIGN KEY (pokemon_form_id) REFERENCES pokemon_forms(id) ON DELETE CASCADE,
  FOREIGN KEY (teammate_pokemon_form_id) REFERENCES pokemon_forms(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS pokemon_counters (
  snapshot_id INTEGER NOT NULL,
  pokemon_form_id INTEGER NOT NULL,
  counter_pokemon_form_id INTEGER NOT NULL,
  score REAL,
  rank INTEGER,
  notes TEXT,
  PRIMARY KEY (snapshot_id, pokemon_form_id, counter_pokemon_form_id),
  FOREIGN KEY (snapshot_id) REFERENCES meta_snapshots(id) ON DELETE CASCADE,
  FOREIGN KEY (pokemon_form_id) REFERENCES pokemon_forms(id) ON DELETE CASCADE,
  FOREIGN KEY (counter_pokemon_form_id) REFERENCES pokemon_forms(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS guide_articles (
  id INTEGER PRIMARY KEY,
  source_id INTEGER NOT NULL,
  pokemon_form_id INTEGER,
  pokemon_name_raw TEXT NOT NULL,
  article_title TEXT NOT NULL,
  source_url TEXT NOT NULL UNIQUE,
  updated_at TEXT,
  summary_text TEXT,
  strengths_text TEXT,
  weaknesses_text TEXT,
  checks_text TEXT,
  fetched_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (source_id) REFERENCES sources(id) ON DELETE CASCADE,
  FOREIGN KEY (pokemon_form_id) REFERENCES pokemon_forms(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS ranking_snapshots (
  id INTEGER PRIMARY KEY,
  source_id INTEGER NOT NULL,
  ranking_code TEXT NOT NULL,
  ranking_label TEXT NOT NULL,
  battle_type TEXT,
  observed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  source_last_updated_at TEXT,
  source_url TEXT,
  notes TEXT,
  FOREIGN KEY (source_id) REFERENCES sources(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_ranking_snapshots_code_time
  ON ranking_snapshots(ranking_code, observed_at DESC);

CREATE TABLE IF NOT EXISTS ranking_snapshot_entries (
  snapshot_id INTEGER NOT NULL,
  rank INTEGER NOT NULL,
  pokemon_form_id INTEGER,
  pokemon_name_raw TEXT NOT NULL,
  display_name TEXT,
  usage_pct REAL,
  tier_label TEXT,
  detail_json TEXT,
  PRIMARY KEY (snapshot_id, rank),
  FOREIGN KEY (snapshot_id) REFERENCES ranking_snapshots(id) ON DELETE CASCADE,
  FOREIGN KEY (pokemon_form_id) REFERENCES pokemon_forms(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_ranking_entries_pokemon
  ON ranking_snapshot_entries(pokemon_form_id, snapshot_id, rank);

CREATE INDEX IF NOT EXISTS idx_guide_articles_pokemon
  ON guide_articles(pokemon_form_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS guide_builds (
  id INTEGER PRIMARY KEY,
  guide_article_id INTEGER NOT NULL,
  pokemon_form_id INTEGER,
  pokemon_name_raw TEXT NOT NULL,
  build_name TEXT NOT NULL,
  display_order INTEGER NOT NULL DEFAULT 0,
  held_item_text TEXT,
  nature_text TEXT,
  ev_spread_text TEXT,
  ability_text TEXT,
  stats_text TEXT,
  summary_text TEXT,
  source_anchor TEXT,
  FOREIGN KEY (guide_article_id) REFERENCES guide_articles(id) ON DELETE CASCADE,
  FOREIGN KEY (pokemon_form_id) REFERENCES pokemon_forms(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS guide_build_moves (
  id INTEGER PRIMARY KEY,
  guide_build_id INTEGER NOT NULL,
  move_id INTEGER,
  move_name_raw TEXT NOT NULL,
  display_order INTEGER NOT NULL DEFAULT 0,
  notes TEXT,
  FOREIGN KEY (guide_build_id) REFERENCES guide_builds(id) ON DELETE CASCADE,
  FOREIGN KEY (move_id) REFERENCES moves(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_guide_build_moves_build
  ON guide_build_moves(guide_build_id, display_order);

CREATE TABLE IF NOT EXISTS search_documents (
  id INTEGER PRIMARY KEY,
  entity_type TEXT NOT NULL,
  entity_id INTEGER NOT NULL,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  source_url TEXT
);

CREATE VIRTUAL TABLE IF NOT EXISTS search_documents_fts
USING fts5(
  title,
  body,
  content='search_documents',
  content_rowid='id',
  tokenize='unicode61'
);

CREATE TRIGGER IF NOT EXISTS search_documents_ai AFTER INSERT ON search_documents BEGIN
  INSERT INTO search_documents_fts(rowid, title, body)
  VALUES (new.id, new.title, new.body);
END;

CREATE TRIGGER IF NOT EXISTS search_documents_ad AFTER DELETE ON search_documents BEGIN
  INSERT INTO search_documents_fts(search_documents_fts, rowid, title, body)
  VALUES ('delete', old.id, old.title, old.body);
END;

CREATE TRIGGER IF NOT EXISTS search_documents_au AFTER UPDATE ON search_documents BEGIN
  INSERT INTO search_documents_fts(search_documents_fts, rowid, title, body)
  VALUES ('delete', old.id, old.title, old.body);
  INSERT INTO search_documents_fts(rowid, title, body)
  VALUES (new.id, new.title, new.body);
END;

CREATE TABLE IF NOT EXISTS team_builds (
  id INTEGER PRIMARY KEY,
  slug TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  source_folder TEXT NOT NULL UNIQUE,
  readme_source_path TEXT NOT NULL,
  summary_text TEXT,
  change_notes_text TEXT,
  selection_notes_text TEXT,
  synergy_notes_text TEXT,
  weakness_notes_text TEXT,
  gameplay_notes_text TEXT,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS team_build_members (
  id INTEGER PRIMARY KEY,
  team_build_id INTEGER NOT NULL,
  slot_no INTEGER NOT NULL,
  pokemon_form_id INTEGER,
  pokemon_name_raw TEXT NOT NULL,
  image_path TEXT,
  held_item_text TEXT,
  nature_text TEXT,
  ability_text TEXT,
  base_stats_text TEXT,
  display_stats_text TEXT,
  right_value_text TEXT,
  notes_text TEXT,
  raw_markdown TEXT NOT NULL,
  FOREIGN KEY (team_build_id) REFERENCES team_builds(id) ON DELETE CASCADE,
  FOREIGN KEY (pokemon_form_id) REFERENCES pokemon_forms(id) ON DELETE SET NULL,
  UNIQUE(team_build_id, slot_no)
);

CREATE INDEX IF NOT EXISTS idx_team_build_members_team
  ON team_build_members(team_build_id, slot_no);

CREATE TABLE IF NOT EXISTS team_build_member_moves (
  id INTEGER PRIMARY KEY,
  team_build_member_id INTEGER NOT NULL,
  move_id INTEGER,
  move_name_raw TEXT NOT NULL,
  pp_text TEXT,
  display_order INTEGER NOT NULL DEFAULT 0,
  FOREIGN KEY (team_build_member_id) REFERENCES team_build_members(id) ON DELETE CASCADE,
  FOREIGN KEY (move_id) REFERENCES moves(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_team_build_member_moves_member
  ON team_build_member_moves(team_build_member_id, display_order);

CREATE TABLE IF NOT EXISTS team_build_documents (
  id INTEGER PRIMARY KEY,
  team_build_id INTEGER NOT NULL,
  document_type TEXT NOT NULL,
  slug TEXT NOT NULL,
  title TEXT NOT NULL,
  source_path TEXT NOT NULL UNIQUE,
  summary_text TEXT,
  opponent_label TEXT,
  battle_at TEXT,
  battle_duration_text TEXT,
  review_frame_path TEXT,
  source_modified_at TEXT,
  raw_markdown TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (team_build_id) REFERENCES team_builds(id) ON DELETE CASCADE,
  UNIQUE(team_build_id, document_type, slug)
);

CREATE INDEX IF NOT EXISTS idx_team_build_documents_team_type_time
  ON team_build_documents(team_build_id, document_type, battle_at DESC, source_modified_at DESC);

CREATE TABLE IF NOT EXISTS team_build_document_assets (
  id INTEGER PRIMARY KEY,
  document_id INTEGER NOT NULL,
  asset_type TEXT NOT NULL,
  asset_path TEXT NOT NULL,
  label TEXT,
  display_order INTEGER NOT NULL DEFAULT 0,
  FOREIGN KEY (document_id) REFERENCES team_build_documents(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_team_build_document_assets_doc
  ON team_build_document_assets(document_id, display_order);
