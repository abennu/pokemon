from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

from .slug import (
    build_form_aliases,
    kana_text_variants,
    normalize_text,
    normalize_text_variants,
    romaji_text_variants,
)

TYPE_NAMES = [
    ("normal", "ノーマル", "Normal"),
    ("fire", "ほのお", "Fire"),
    ("water", "みず", "Water"),
    ("electric", "でんき", "Electric"),
    ("grass", "くさ", "Grass"),
    ("ice", "こおり", "Ice"),
    ("fighting", "かくとう", "Fighting"),
    ("poison", "どく", "Poison"),
    ("ground", "じめん", "Ground"),
    ("flying", "ひこう", "Flying"),
    ("psychic", "エスパー", "Psychic"),
    ("bug", "むし", "Bug"),
    ("rock", "いわ", "Rock"),
    ("ghost", "ゴースト", "Ghost"),
    ("dragon", "ドラゴン", "Dragon"),
    ("dark", "あく", "Dark"),
    ("steel", "はがね", "Steel"),
    ("fairy", "フェアリー", "Fairy"),
]

TYPE_CHART: dict[str, dict[str, float]] = {
    "normal": {"rock": 0.5, "ghost": 0.0, "steel": 0.5},
    "fire": {"fire": 0.5, "water": 0.5, "grass": 2.0, "ice": 2.0, "bug": 2.0, "rock": 0.5, "dragon": 0.5, "steel": 2.0},
    "water": {"fire": 2.0, "water": 0.5, "grass": 0.5, "ground": 2.0, "rock": 2.0, "dragon": 0.5},
    "electric": {"water": 2.0, "electric": 0.5, "grass": 0.5, "ground": 0.0, "flying": 2.0, "dragon": 0.5},
    "grass": {"fire": 0.5, "water": 2.0, "grass": 0.5, "poison": 0.5, "ground": 2.0, "flying": 0.5, "bug": 0.5, "rock": 2.0, "dragon": 0.5, "steel": 0.5},
    "ice": {"fire": 0.5, "water": 0.5, "grass": 2.0, "ground": 2.0, "flying": 2.0, "dragon": 2.0, "steel": 0.5, "ice": 0.5},
    "fighting": {"normal": 2.0, "ice": 2.0, "poison": 0.5, "flying": 0.5, "psychic": 0.5, "bug": 0.5, "rock": 2.0, "ghost": 0.0, "dark": 2.0, "steel": 2.0, "fairy": 0.5},
    "poison": {"grass": 2.0, "poison": 0.5, "ground": 0.5, "rock": 0.5, "ghost": 0.5, "steel": 0.0, "fairy": 2.0},
    "ground": {"fire": 2.0, "electric": 2.0, "grass": 0.5, "poison": 2.0, "flying": 0.0, "bug": 0.5, "rock": 2.0, "steel": 2.0},
    "flying": {"electric": 0.5, "grass": 2.0, "fighting": 2.0, "bug": 2.0, "rock": 0.5, "steel": 0.5},
    "psychic": {"fighting": 2.0, "poison": 2.0, "psychic": 0.5, "dark": 0.0, "steel": 0.5},
    "bug": {"fire": 0.5, "grass": 2.0, "fighting": 0.5, "poison": 0.5, "flying": 0.5, "psychic": 2.0, "ghost": 0.5, "dark": 2.0, "steel": 0.5, "fairy": 0.5},
    "rock": {"fire": 2.0, "ice": 2.0, "fighting": 0.5, "ground": 0.5, "flying": 2.0, "bug": 2.0, "steel": 0.5},
    "ghost": {"normal": 0.0, "psychic": 2.0, "ghost": 2.0, "dark": 0.5},
    "dragon": {"dragon": 2.0, "steel": 0.5, "fairy": 0.0},
    "dark": {"fighting": 0.5, "psychic": 2.0, "ghost": 2.0, "dark": 0.5, "fairy": 0.5},
    "steel": {"fire": 0.5, "water": 0.5, "electric": 0.5, "ice": 2.0, "rock": 2.0, "steel": 0.5, "fairy": 2.0},
    "fairy": {"fire": 0.5, "fighting": 2.0, "poison": 0.5, "dragon": 2.0, "dark": 2.0, "steel": 0.5},
}

SOURCE_ROWS = [
    ("official-champions", "Pokémon Champions Official", "https://champions.pokemon.com/en-us/", "official", 1440, "ルール・VP・レギュレーション用"),
    ("official-home", "Pokémon HOME Official", "https://home.pokemon.com/en-us/move/", "official", 1440, "連携制約・来訪用"),
    ("pokeapi", "PokéAPI", "https://pokeapi.co/docs/v2", "api", 10080, "静的ポケモン/技/特性データ用"),
    ("pikalytics", "Pikalytics", "https://www.pikalytics.com/", "meta", 180, "メタ統計用"),
    ("jp-meta-composite", "Japanese Meta Composite", "https://gamewith.jp/pokemon-champions/", "meta", 720, "日本語ランキングソースの合成 top100 用"),
    ("gamewith", "GameWith Pokémon Champions", "https://gamewith.jp/pokemon-champions", "guide", 1440, "育成論/ビルド用"),
    ("game8", "Game8 Pokémon Champions", "https://game8.co/games/Pokemon-Champions", "guide", 1440, "育成論/ビルド用"),
    ("altema", "アルテマ Pokémon Champions", "https://altema.jp/pokemonchampions", "guide", 1440, "育成論/ビルド用"),
    ("opgg", "OP.GG Pokémon Champions", "https://op.gg/pokemon-champions", "supplement", 1440, "補助一覧用"),
]

FORMAT_ROWS = [
    ("ranked-singles", "Ranked Singles", "ranked", "singles", 1, 1),
    ("ranked-doubles", "Ranked Doubles", "ranked", "doubles", 1, 1),
    ("casual-singles", "Casual Singles", "casual", "singles", 0, 1),
    ("casual-doubles", "Casual Doubles", "casual", "doubles", 0, 1),
    ("private-singles", "Private Singles", "private", "singles", 0, 1),
    ("private-doubles", "Private Doubles", "private", "doubles", 0, 1),
]


def connect(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def initialize_database(conn: sqlite3.Connection, schema_path: str | Path) -> None:
    sql = Path(schema_path).read_text(encoding="utf-8")
    conn.executescript(sql)
    _ensure_guide_build_columns(conn)
    conn.commit()


def _ensure_guide_build_columns(conn: sqlite3.Connection) -> None:
    columns = {
        str(row["name"])
        for row in conn.execute("PRAGMA table_info(guide_builds)").fetchall()
    }
    if "stats_text" not in columns:
        conn.execute("ALTER TABLE guide_builds ADD COLUMN stats_text TEXT")


def seed_defaults(conn: sqlite3.Connection) -> None:
    conn.executemany(
        """
        INSERT INTO sources (code, name, base_url, source_kind, default_ttl_minutes, notes)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(code) DO UPDATE SET
          name = excluded.name,
          base_url = excluded.base_url,
          source_kind = excluded.source_kind,
          default_ttl_minutes = excluded.default_ttl_minutes,
          notes = excluded.notes
        """,
        SOURCE_ROWS,
    )
    conn.executemany(
        """
        INSERT INTO types (slug, name_ja, name_en)
        VALUES (?, ?, ?)
        ON CONFLICT(slug) DO UPDATE SET
          name_ja = excluded.name_ja,
          name_en = excluded.name_en
        """,
        TYPE_NAMES,
    )
    rel_rows: list[tuple[str, str, float]] = []
    for atk, _, _ in TYPE_NAMES:
        for deff, _, _ in TYPE_NAMES:
            rel_rows.append((atk, deff, TYPE_CHART.get(atk, {}).get(deff, 1.0)))
    conn.executemany(
        """
        INSERT INTO type_relations (attacking_type, defending_type, multiplier)
        VALUES (?, ?, ?)
        ON CONFLICT(attacking_type, defending_type) DO UPDATE SET
          multiplier = excluded.multiplier
        """,
        rel_rows,
    )
    conn.executemany(
        """
        INSERT INTO formats (code, name, battle_mode, battle_type, is_ranked, is_active)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(code) DO UPDATE SET
          name = excluded.name,
          battle_mode = excluded.battle_mode,
          battle_type = excluded.battle_type,
          is_ranked = excluded.is_ranked,
          is_active = excluded.is_active
        """,
        FORMAT_ROWS,
    )
    conn.commit()


def get_source_id(conn: sqlite3.Connection, code: str) -> int:
    row = conn.execute("SELECT id FROM sources WHERE code = ?", (code,)).fetchone()
    if row is None:
        raise KeyError(f"Unknown source code: {code}")
    return int(row["id"])


def save_raw_document(
    conn: sqlite3.Connection,
    *,
    source_code: str,
    source_key: str,
    url: str,
    body: str,
    content_type: str | None = None,
    parser_version: str | None = None,
    source_last_updated_at: str | None = None,
) -> int:
    source_id = get_source_id(conn, source_code)
    conn.execute(
        """
        INSERT INTO raw_documents (
          source_id, source_key, url, content_type, source_last_updated_at, parser_version, body
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (source_id, source_key, url, content_type, source_last_updated_at, parser_version, body),
    )
    row = conn.execute("SELECT last_insert_rowid() AS id").fetchone()
    return int(row["id"])


def upsert_alias(conn: sqlite3.Connection, pokemon_form_id: int, alias_text: str, alias_source: str) -> None:
    alias_text = (alias_text or "").strip()
    if not alias_text:
        return
    conn.execute(
        """
        INSERT INTO pokemon_aliases (pokemon_form_id, alias_text, alias_normalized, alias_source)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(pokemon_form_id, alias_normalized, alias_source) DO UPDATE SET
          alias_text = excluded.alias_text
        """,
        (pokemon_form_id, alias_text, normalize_text(alias_text), alias_source),
    )


def compute_and_store_weaknesses(
    conn: sqlite3.Connection,
    pokemon_form_id: int,
    type1: str,
    type2: str | None,
    calc_basis: str = "typing_only",
) -> None:
    rows = conn.execute(
        "SELECT attacking_type, defending_type, multiplier FROM type_relations ORDER BY attacking_type",
    ).fetchall()
    per_attack: dict[str, float] = {}
    for row in rows:
        if row["defending_type"] == type1:
            per_attack[str(row["attacking_type"])] = float(row["multiplier"])
    if type2:
        rows2 = conn.execute(
            "SELECT attacking_type, multiplier FROM type_relations WHERE defending_type = ? ORDER BY attacking_type",
            (type2,),
        ).fetchall()
        second_map = {str(row["attacking_type"]): float(row["multiplier"]) for row in rows2}
        for attack, mult in list(per_attack.items()):
            per_attack[attack] = mult * second_map.get(attack, 1.0)
    conn.execute(
        "DELETE FROM pokemon_weakness_profile WHERE pokemon_form_id = ? AND calc_basis = ?",
        (pokemon_form_id, calc_basis),
    )
    conn.executemany(
        """
        INSERT INTO pokemon_weakness_profile (pokemon_form_id, attacking_type, multiplier, calc_basis)
        VALUES (?, ?, ?, ?)
        """,
        [(pokemon_form_id, attack, mult, calc_basis) for attack, mult in per_attack.items()],
    )


def rebuild_pokemon_search_document(conn: sqlite3.Connection, pokemon_form_id: int) -> None:
    pokemon = conn.execute(
        """
        SELECT pf.*, t1.name_ja AS type1_ja, t2.name_ja AS type2_ja
        FROM pokemon_forms pf
        LEFT JOIN types t1 ON t1.slug = pf.type1
        LEFT JOIN types t2 ON t2.slug = pf.type2
        WHERE pf.id = ?
        """,
        (pokemon_form_id,),
    ).fetchone()
    if pokemon is None:
        return
    aliases = [
        r["alias_text"]
        for r in conn.execute(
            "SELECT alias_text FROM pokemon_aliases WHERE pokemon_form_id = ? ORDER BY alias_text",
            (pokemon_form_id,),
        ).fetchall()
    ]
    lines = [
        f"Japanese Name: {pokemon['name_ja']}",
        f"English Name: {pokemon['name_en']}",
        f"Types: {pokemon['type1']} {pokemon['type2'] or ''}".strip(),
        f"Base Stats: HP {pokemon['base_hp']} Atk {pokemon['base_atk']} Def {pokemon['base_def']} SpA {pokemon['base_spa']} SpD {pokemon['base_spd']} Spe {pokemon['base_spe']}",
    ]
    if aliases:
        lines.append("Aliases: " + ", ".join(aliases))
    conn.execute(
        "DELETE FROM search_documents WHERE entity_type = 'pokemon_form' AND entity_id = ?",
        (pokemon_form_id,),
    )
    conn.execute(
        """
        INSERT INTO search_documents (entity_type, entity_id, title, body, source_url)
        VALUES ('pokemon_form', ?, ?, ?, ?)
        """,
        (
            pokemon_form_id,
            f"{pokemon['name_ja']} / {pokemon['name_en']}",
            "\n".join(lines),
            pokemon["source_url"],
        ),
    )


_JAPANESE_TEXT_RE = re.compile(r"[ぁ-んァ-ヶ一-龠]")


def _has_japanese_text(value: Any) -> bool:
    return bool(_JAPANESE_TEXT_RE.search(str(value or "")))


def _load_alias_rows_by_form(
    conn: sqlite3.Connection,
    pokemon_form_ids: list[int],
) -> dict[int, list[dict[str, Any]]]:
    if not pokemon_form_ids:
        return {}
    placeholders = ",".join("?" for _ in pokemon_form_ids)
    rows = conn.execute(
        f"""
        SELECT pokemon_form_id, alias_text, alias_source
        FROM pokemon_aliases
        WHERE pokemon_form_id IN ({placeholders})
        ORDER BY CASE alias_source
                   WHEN 'manual' THEN 1
                   WHEN 'pokeapi' THEN 2
                   WHEN 'form' THEN 3
                   ELSE 9
                 END ASC,
                 alias_text ASC
        """,
        tuple(pokemon_form_ids),
    ).fetchall()
    aliases_by_form: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        aliases_by_form.setdefault(int(row["pokemon_form_id"]), []).append(dict(row))
    return aliases_by_form


def preferred_display_name_ja(
    row: dict[str, Any] | sqlite3.Row,
    alias_rows: list[dict[str, Any]] | None = None,
    matched_alias: str | None = None,
) -> str:
    row_dict = dict(row)
    base_name = str(row_dict.get("name_ja") or row_dict.get("name_en") or "").strip()
    form_slug = str(row_dict.get("form_slug") or "").strip()
    if not form_slug:
        return base_name

    base_name_normalized = normalize_text(base_name)
    generated_aliases = build_form_aliases(
        str(row_dict.get("name_ja") or ""),
        str(row_dict.get("name_en") or ""),
        form_slug,
    )

    preferred_generated: list[str] = []
    generic_generated: list[str] = []
    generic_fallback_normalized = normalize_text(f"{row_dict.get('name_ja') or ''}({form_slug})")
    for alias in generated_aliases:
        normalized = normalize_text(alias)
        if not normalized or normalized == base_name_normalized or not _has_japanese_text(alias):
            continue
        if normalized == generic_fallback_normalized:
            generic_generated.append(alias)
        else:
            preferred_generated.append(alias)

    if preferred_generated:
        return preferred_generated[0]

    candidates: list[str] = []
    if matched_alias:
        candidates.append(str(matched_alias).strip())
    for alias_row in alias_rows or []:
        candidates.append(str(alias_row.get("alias_text") or "").strip())
    candidates.extend(generic_generated)

    seen: set[str] = set()
    ranked: list[tuple[tuple[int, int, int, str], str]] = []
    for candidate in candidates:
        normalized = normalize_text(candidate)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        if normalized == base_name_normalized:
            continue
        if not _has_japanese_text(candidate):
            continue
        latin_count = sum(1 for ch in candidate if "a" <= ch.lower() <= "z")
        ranked.append(((latin_count, len(candidate), 0 if candidate.startswith("メガ") else 1, candidate), candidate))

    if ranked:
        ranked.sort(key=lambda item: item[0])
        return ranked[0][1]

    return base_name


def _values_cte(name: str, count: int) -> str:
    return f"{name}(value) AS (VALUES {', '.join('(?)' for _ in range(count))})"


def _matches_any_prefix(value: str, prefixes: list[str]) -> bool:
    return any(value.startswith(prefix) for prefix in prefixes)


def _contains_any_exact(values: list[str], candidates: set[str]) -> bool:
    return any(value in candidates for value in values)


def _matches_any_variant_prefix(values: list[str], prefixes: list[str]) -> bool:
    return any(_matches_any_prefix(value, prefixes) for value in values)


def find_pokemon_form_id(conn: sqlite3.Connection, query: str) -> int | None:
    q = (query or "").strip()
    if not q:
        return None
    query_variants = kana_text_variants(q)
    normalized_variants = normalize_text_variants(q)
    query_cte = _values_cte("query_variants", len(query_variants))
    normalized_cte = _values_cte("normalized_variants", len(normalized_variants))
    exact = conn.execute(
        f"""
        WITH {normalized_cte}
        SELECT pa.pokemon_form_id AS id
        FROM pokemon_aliases pa
        JOIN pokemon_forms pf ON pf.id = pa.pokemon_form_id
        WHERE pa.alias_normalized IN (SELECT value FROM normalized_variants)
        ORDER BY pa.alias_source = 'manual' DESC,
                 pa.alias_source = 'pokeapi' DESC,
                 CASE WHEN COALESCE(pf.form_slug, '') = '' THEN 0 ELSE 1 END ASC,
                 pf.is_mega ASC,
                 length(COALESCE(pf.form_slug, '')) ASC,
                 pa.alias_text ASC,
                 pf.id ASC
        LIMIT 1
        """,
        tuple(normalized_variants),
    ).fetchone()
    if exact:
        return int(exact["id"])

    exact_name = conn.execute(
        f"""
        WITH {query_cte}
        SELECT id
        FROM pokemon_forms
        WHERE lower(name_en) IN (SELECT lower(value) FROM query_variants)
           OR name_ja IN (SELECT value FROM query_variants)
        ORDER BY is_champions_available DESC,
                 CASE WHEN COALESCE(form_slug, '') = '' THEN 0 ELSE 1 END ASC,
                 is_mega ASC,
                 length(COALESCE(form_slug, '')) ASC,
                 id ASC
        LIMIT 1
        """,
        tuple(query_variants),
    ).fetchone()
    if exact_name:
        return int(exact_name["id"])

    like = conn.execute(
        f"""
        WITH {query_cte},
             {normalized_cte}
        SELECT pf.id
        FROM pokemon_forms pf
        LEFT JOIN pokemon_aliases pa ON pa.pokemon_form_id = pf.id
        WHERE EXISTS (
                SELECT 1
                FROM query_variants qv
                WHERE pf.name_en LIKE '%' || qv.value || '%'
                   OR pf.name_ja LIKE '%' || qv.value || '%'
                   OR pa.alias_text LIKE '%' || qv.value || '%'
              )
           OR EXISTS (
                SELECT 1
                FROM normalized_variants nv
                WHERE pa.alias_normalized LIKE '%' || nv.value || '%'
              )
        GROUP BY pf.id
        ORDER BY pf.is_champions_available DESC,
                 CASE WHEN COALESCE(pf.form_slug, '') = '' THEN 0 ELSE 1 END ASC,
                 pf.is_mega ASC,
                 length(COALESCE(pf.form_slug, '')) ASC,
                 pf.id ASC
        LIMIT 1
        """,
        tuple(query_variants) + tuple(normalized_variants),
    ).fetchone()
    if like:
        return int(like["id"])
    return None


def list_pokemon_search_results(conn: sqlite3.Connection, query: str, limit: int = 20) -> list[dict[str, Any]]:
    q = (query or "").strip()
    if not q:
        return []
    query_variants = kana_text_variants(q)
    normalized_variants = normalize_text_variants(q)
    query_cte = _values_cte("query_variants", len(query_variants))
    normalized_cte = _values_cte("normalized_variants", len(normalized_variants))
    rows = conn.execute(
        f"""
        WITH {query_cte},
             {normalized_cte},
             matched AS (
          SELECT pf.id,
                 pf.name_ja,
                 pf.name_en,
                 pf.form_slug,
                 pf.is_mega,
                 pf.type1,
                 pf.type2,
                 t1.name_ja AS type1_ja,
                 t2.name_ja AS type2_ja,
                 pf.is_champions_available,
                 MIN(CASE
                       WHEN pa.alias_normalized IN (SELECT value FROM normalized_variants) THEN 0
                       WHEN pf.name_ja IN (SELECT value FROM query_variants)
                         OR lower(pf.name_en) IN (SELECT lower(value) FROM query_variants) THEN 1
                       WHEN EXISTS (
                              SELECT 1
                              FROM normalized_variants nv
                              WHERE pa.alias_normalized LIKE nv.value || '%'
                            )
                         OR EXISTS (
                              SELECT 1
                              FROM query_variants qv
                              WHERE pa.alias_text LIKE qv.value || '%'
                                 OR pf.name_ja LIKE qv.value || '%'
                                 OR pf.name_en LIKE qv.value || '%'
                            ) THEN 2
                       WHEN EXISTS (
                              SELECT 1
                              FROM normalized_variants nv
                              WHERE pa.alias_normalized LIKE '%' || nv.value || '%'
                            )
                         OR EXISTS (
                              SELECT 1
                              FROM query_variants qv
                              WHERE pa.alias_text LIKE '%' || qv.value || '%'
                                 OR pf.name_ja LIKE '%' || qv.value || '%'
                                 OR pf.name_en LIKE '%' || qv.value || '%'
                            ) THEN 3
                       ELSE 9
                     END) AS score
          FROM pokemon_forms pf
          LEFT JOIN types t1 ON t1.slug = pf.type1
          LEFT JOIN types t2 ON t2.slug = pf.type2
          LEFT JOIN pokemon_aliases pa ON pa.pokemon_form_id = pf.id
          WHERE pa.alias_normalized IN (SELECT value FROM normalized_variants)
             OR pf.name_ja IN (SELECT value FROM query_variants)
             OR lower(pf.name_en) IN (SELECT lower(value) FROM query_variants)
             OR EXISTS (
                  SELECT 1
                  FROM normalized_variants nv
                  WHERE pa.alias_normalized LIKE '%' || nv.value || '%'
                )
             OR EXISTS (
                  SELECT 1
                  FROM query_variants qv
                  WHERE pa.alias_text LIKE '%' || qv.value || '%'
                     OR pf.name_ja LIKE '%' || qv.value || '%'
                     OR pf.name_en LIKE '%' || qv.value || '%'
                )
          GROUP BY pf.id, pf.name_ja, pf.name_en, pf.form_slug, pf.is_mega, pf.type1, pf.type2, t1.name_ja, t2.name_ja, pf.is_champions_available
        )
        SELECT *
        FROM matched
        ORDER BY score ASC,
                 is_champions_available DESC,
                 CASE WHEN COALESCE(form_slug, '') = '' THEN 0 ELSE 1 END ASC,
                 is_mega ASC,
                 length(COALESCE(form_slug, '')) ASC,
                 name_en ASC
        LIMIT ?
        """,
        tuple(query_variants) + tuple(normalized_variants) + (limit,),
    ).fetchall()
    results = [dict(r) for r in rows]
    aliases_by_form = _load_alias_rows_by_form(conn, [int(row["id"]) for row in results])
    for row in results:
        row["display_name_ja"] = preferred_display_name_ja(
            row,
            alias_rows=aliases_by_form.get(int(row["id"]), []),
        )
    return results


def list_pokemon_name_prefix_results(conn: sqlite3.Connection, query: str, limit: int = 8) -> list[dict[str, Any]]:
    normalized_variants = normalize_text_variants((query or "").strip())
    if not normalized_variants:
        return []
    normalized_variant_set = set(normalized_variants)

    rows = conn.execute(
        """
        SELECT pf.id,
               pf.name_ja,
               pf.name_en,
               pf.form_slug,
               pf.is_mega,
               pf.type1,
               pf.type2,
               t1.name_ja AS type1_ja,
               t2.name_ja AS type2_ja,
               pf.is_champions_available
        FROM pokemon_forms pf
        LEFT JOIN types t1 ON t1.slug = pf.type1
        LEFT JOIN types t2 ON t2.slug = pf.type2
        """
    ).fetchall()
    aliases_by_form = _load_alias_rows_by_form(conn, [int(row["id"]) for row in rows])

    matched: list[dict[str, Any]] = []
    for row in rows:
        row_dict = dict(row)
        name_ja_normalized = normalize_text(str(row_dict["name_ja"] or ""))
        name_ja_romaji_variants = romaji_text_variants(str(row_dict["name_ja"] or ""))
        name_en_normalized = normalize_text(str(row_dict["name_en"] or ""))
        alias_rows = aliases_by_form.get(int(row_dict["id"]), [])

        score: int | None = None
        matched_alias = ""
        for alias_row in alias_rows:
            alias_text = str(alias_row.get("alias_text") or "").strip()
            alias_normalized = normalize_text(alias_text)
            if alias_normalized in normalized_variant_set:
                score = 0
                matched_alias = alias_text
                break
            alias_romaji_variants = romaji_text_variants(alias_text)
            if _contains_any_exact(alias_romaji_variants, normalized_variant_set) and (score is None or score > 1):
                score = 1
                matched_alias = alias_text
            if _matches_any_prefix(alias_normalized, normalized_variants) and (score is None or score > 2):
                score = 2
                matched_alias = alias_text
            if _matches_any_variant_prefix(alias_romaji_variants, normalized_variants) and (score is None or score > 3):
                score = 3
                matched_alias = alias_text

        if name_ja_normalized in normalized_variant_set and (score is None or score > 1):
            score = 1
        elif _contains_any_exact(name_ja_romaji_variants, normalized_variant_set) and (score is None or score > 2):
            score = 2
        elif _matches_any_prefix(name_ja_normalized, normalized_variants) and (score is None or score > 4):
            score = 4
        elif _matches_any_variant_prefix(name_ja_romaji_variants, normalized_variants) and (score is None or score > 5):
            score = 5
        elif name_en_normalized in normalized_variant_set and (score is None or score > 6):
            score = 6
        elif _matches_any_prefix(name_en_normalized, normalized_variants) and (score is None or score > 7):
            score = 7

        if score is None:
            continue

        row_dict["score"] = score
        row_dict["display_name_ja"] = preferred_display_name_ja(
            row_dict,
            alias_rows=alias_rows,
            matched_alias=matched_alias or None,
        )
        matched.append(row_dict)

    matched.sort(
        key=lambda row: (
            int(row["score"]),
            -int(row["is_champions_available"]),
            0 if not str(row.get("form_slug") or "") else 1,
            int(row.get("is_mega") or 0),
            len(str(row.get("form_slug") or "")),
            len(str(row["name_ja"] or "")),
            str(row["name_en"] or ""),
        )
    )
    return [{key: value for key, value in row.items() if key != "score"} for row in matched[:limit]]


def get_latest_snapshot_id(conn: sqlite3.Connection, format_code: str | None = None) -> int | None:
    if format_code:
        row = conn.execute(
            "SELECT id FROM meta_snapshots WHERE source_format_code = ? ORDER BY observed_at DESC, id DESC LIMIT 1",
            (format_code,),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT id FROM meta_snapshots ORDER BY observed_at DESC, id DESC LIMIT 1",
        ).fetchone()
    return int(row["id"]) if row else None


def fetchall_dicts(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(sql, params).fetchall()]
