-- 1) ポケモンの基本情報
SELECT
  pf.name_ja,
  pf.name_en,
  pf.type1,
  pf.type2,
  pf.base_hp,
  pf.base_atk,
  pf.base_def,
  pf.base_spa,
  pf.base_spd,
  pf.base_spe
FROM pokemon_forms pf
WHERE pf.name_ja = 'ガオガエン' OR pf.name_en = 'Incineroar';

-- 2) 弱点一覧
SELECT
  pf.name_ja,
  pwp.attacking_type,
  pwp.multiplier
FROM pokemon_forms pf
JOIN pokemon_weakness_profile pwp
  ON pwp.pokemon_form_id = pf.id
WHERE pf.name_en = 'Palafin'
  AND pwp.multiplier > 1
ORDER BY pwp.multiplier DESC, pwp.attacking_type;

-- 3) 最新スナップショットでの上位技
WITH latest AS (
  SELECT id
  FROM meta_snapshots
  WHERE source_format_code = 'championspreview'
  ORDER BY observed_at DESC
  LIMIT 1
)
SELECT
  pf.name_en AS pokemon,
  m.name_en AS move_name,
  pmu.usage_pct,
  pmu.rank
FROM latest
JOIN pokemon_move_usage pmu ON pmu.snapshot_id = latest.id
JOIN pokemon_forms pf ON pf.id = pmu.pokemon_form_id
JOIN moves m ON m.id = pmu.move_id
WHERE pf.name_en = 'Palafin'
ORDER BY pmu.rank ASC;

-- 4) 最新ガイド記事の build
SELECT
  ga.article_title,
  gb.build_name,
  gb.held_item_text,
  gb.nature_text,
  gb.ev_spread_text,
  gb.summary_text,
  ga.source_url
FROM guide_articles ga
JOIN guide_builds gb ON gb.guide_article_id = ga.id
WHERE ga.pokemon_name_raw = 'Palafin'
ORDER BY ga.updated_at DESC, gb.display_order ASC;

-- 5) こおり弱点が 2 倍以上のポケモン
SELECT
  pf.name_ja,
  pf.name_en,
  pwp.multiplier
FROM pokemon_forms pf
JOIN pokemon_weakness_profile pwp
  ON pwp.pokemon_form_id = pf.id
WHERE pwp.attacking_type = 'ice'
  AND pwp.multiplier >= 2
ORDER BY pwp.multiplier DESC, pf.name_en;
