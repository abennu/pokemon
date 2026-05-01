from __future__ import annotations

import sqlite3
import re
from typing import Any

from .db import find_pokemon_form_id, get_source_id
from .slug import normalize_text, slugify_simple


MEGA_ITEM_EXCLUSIONS = {"eviolite"}


def has_japanese_text(text: str) -> bool:
    return any(
        ("\u3040" <= ch <= "\u309f")
        or ("\u30a0" <= ch <= "\u30ff")
        or ("\u3400" <= ch <= "\u4dbf")
        or ("\u4e00" <= ch <= "\u9fff")
        for ch in text
    )


def move_name_to_slug(move_name: str) -> str:
    if has_japanese_text(move_name):
        return move_name.strip().lower().replace(" ", "-")
    return slugify_simple(move_name)


def upsert_guide_article(conn: sqlite3.Connection, source_code: str, article: dict[str, Any]) -> tuple[int, int | None]:
    source_id = get_source_id(conn, source_code)
    pokemon_name_raw = str(article["pokemon_name_raw"])
    pokemon_form_id = find_pokemon_form_id(conn, pokemon_name_raw)
    conn.execute(
        """
        INSERT INTO guide_articles (
          source_id, pokemon_form_id, pokemon_name_raw, article_title, source_url,
          updated_at, summary_text, strengths_text, weaknesses_text, checks_text
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(source_url) DO UPDATE SET
          pokemon_form_id = excluded.pokemon_form_id,
          pokemon_name_raw = excluded.pokemon_name_raw,
          article_title = excluded.article_title,
          updated_at = excluded.updated_at,
          summary_text = excluded.summary_text,
          strengths_text = excluded.strengths_text,
          weaknesses_text = excluded.weaknesses_text,
          checks_text = excluded.checks_text,
          fetched_at = CURRENT_TIMESTAMP
        """,
        (
            source_id,
            pokemon_form_id,
            pokemon_name_raw,
            article["article_title"],
            article["source_url"],
            article.get("updated_at"),
            article.get("summary_text"),
            article.get("strengths_text"),
            article.get("weaknesses_text"),
            article.get("checks_text"),
        ),
    )
    row = conn.execute("SELECT id FROM guide_articles WHERE source_url = ?", (article["source_url"],)).fetchone()
    article_id = int(row["id"])
    conn.execute("DELETE FROM guide_builds WHERE guide_article_id = ?", (article_id,))
    return article_id, pokemon_form_id


def localize_ability_text(conn: sqlite3.Connection, ability_name: str | None) -> str | None:
    if not ability_name:
        return ability_name
    row = conn.execute(
        """
        SELECT name_ja
        FROM abilities
        WHERE lower(name_en) = lower(?)
           OR name_ja = ?
           OR slug = lower(replace(?, ' ', '-'))
        LIMIT 1
        """,
        (ability_name, ability_name, ability_name),
    ).fetchone()
    return row["name_ja"] if row else None


def is_mega_item_text(item_name: str | None) -> bool:
    text = str(item_name or "").strip()
    if not text:
        return False
    normalized = normalize_text(text)
    if normalized in MEGA_ITEM_EXCLUSIONS:
        return False
    if "ナイト" in text:
        return True
    return normalized.endswith("ite") or normalized.endswith("itex") or normalized.endswith("itey") or normalized.endswith("itez")


def _desired_mega_form_slug(*values: Any) -> str | None:
    for value in values:
        text = str(value or "").strip()
        normalized = normalize_text(str(value or ""))
        if not normalized:
            continue
        lower_text = text.lower()
        if re.search(r"(?:\s|[-_])x$", lower_text) or normalized.endswith("ナイトx") or normalized.endswith("itex"):
            return "mega-x"
        if re.search(r"(?:\s|[-_])y$", lower_text) or normalized.endswith("ナイトy") or normalized.endswith("itey"):
            return "mega-y"
        if re.search(r"(?:\s|[-_])z$", lower_text) or normalized.endswith("ナイトz") or normalized.endswith("itez"):
            return "mega-z"
    return None


def _mega_form_id_matching_text(conn: sqlite3.Connection, *values: Any) -> int | None:
    normalized_texts = [
        normalize_text(str(value or ""))
        for value in values
        if normalize_text(str(value or ""))
    ]
    if not normalized_texts:
        return None

    rows = conn.execute(
        """
        SELECT pf.id,
               pf.form_slug,
               pa.alias_text
        FROM pokemon_forms pf
        JOIN pokemon_aliases pa ON pa.pokemon_form_id = pf.id
        WHERE pf.is_mega = 1
          AND pa.alias_source = 'form'
        """
    ).fetchall()
    matches: list[tuple[int, int, int]] = []
    desired_form_slug = _desired_mega_form_slug(*values)
    for row in rows:
        alias_normalized = normalize_text(row["alias_text"])
        if not alias_normalized:
            continue
        if not any(alias_normalized in text for text in normalized_texts):
            continue
        form_rank = 0 if desired_form_slug and row["form_slug"] == desired_form_slug else 1
        matches.append((form_rank, -len(alias_normalized), int(row["id"])))

    if not matches:
        return None
    matches.sort()
    return matches[0][2]


def _mega_form_id_for_species(
    conn: sqlite3.Connection,
    pokemon_form_id: int | None,
    *,
    desired_form_slug: str | None,
) -> int | None:
    if pokemon_form_id is None:
        return None
    row = conn.execute(
        """
        SELECT species_slug
        FROM pokemon_forms
        WHERE id = ?
        """,
        (pokemon_form_id,),
    ).fetchone()
    if row is None:
        return None

    params: list[Any] = [row["species_slug"]]
    form_order = "1"
    if desired_form_slug:
        form_order = "CASE WHEN form_slug = ? THEN 0 ELSE 1 END"
        params.append(desired_form_slug)
    params.append("mega")
    mega_row = conn.execute(
        f"""
        SELECT id
        FROM pokemon_forms
        WHERE species_slug = ?
          AND is_mega = 1
        ORDER BY {form_order},
                 CASE WHEN form_slug = ? THEN 0 ELSE 1 END,
                 form_slug ASC,
                 id ASC
        LIMIT 1
        """,
        tuple(params),
    ).fetchone()
    return int(mega_row["id"]) if mega_row else None


def _form_is_mega(conn: sqlite3.Connection, pokemon_form_id: int | None) -> bool:
    if pokemon_form_id is None:
        return False
    row = conn.execute(
        """
        SELECT is_mega
        FROM pokemon_forms
        WHERE id = ?
        """,
        (pokemon_form_id,),
    ).fetchone()
    return bool(row and row["is_mega"])


def _canonical_ability_text_for_form(conn: sqlite3.Connection, pokemon_form_id: int | None) -> str | None:
    if pokemon_form_id is None:
        return None
    row = conn.execute(
        """
        SELECT COALESCE(a.name_ja, a.name_en) AS ability_name
        FROM pokemon_abilities pa
        JOIN abilities a ON a.id = pa.ability_id
        WHERE pa.pokemon_form_id = ?
        ORDER BY CASE pa.slot
                   WHEN 'ability1' THEN 1
                   WHEN 'ability2' THEN 2
                   WHEN 'hidden' THEN 3
                   ELSE 4
                 END,
                 a.id ASC
        LIMIT 1
        """,
        (pokemon_form_id,),
    ).fetchone()
    return str(row["ability_name"]) if row and row["ability_name"] else None


def normalize_guide_build_for_storage(
    conn: sqlite3.Connection,
    *,
    pokemon_form_id: int | None,
    pokemon_name_raw: str,
    build: dict[str, Any],
) -> tuple[int | None, str | None]:
    build_name = build.get("build_name")
    held_item_text = build.get("held_item_text")
    matched_mega_form_id = _mega_form_id_matching_text(
        conn,
        pokemon_name_raw,
        build_name,
        held_item_text,
    )
    is_mega_build = matched_mega_form_id is not None or is_mega_item_text(
        str(held_item_text or "")
    )

    build_form_id = pokemon_form_id
    if matched_mega_form_id is not None:
        build_form_id = matched_mega_form_id
    elif is_mega_build:
        species_mega_id = _mega_form_id_for_species(
            conn,
            pokemon_form_id,
            desired_form_slug=_desired_mega_form_slug(build_name, held_item_text),
        )
        if species_mega_id is not None:
            build_form_id = species_mega_id

    ability_text = localize_ability_text(conn, build.get("ability_text"))
    if is_mega_build and _form_is_mega(conn, build_form_id):
        ability_text = _canonical_ability_text_for_form(conn, build_form_id) or ability_text
    return build_form_id, ability_text


def ensure_move(conn: sqlite3.Connection, move_name: str) -> int:
    slug = move_name_to_slug(move_name)
    row = conn.execute(
        """
        SELECT id
        FROM moves
        WHERE lower(name_en) = lower(?)
           OR name_ja = ?
           OR slug = ?
        LIMIT 1
        """,
        (move_name, move_name, slug),
    ).fetchone()
    if row is not None:
        return int(row["id"])

    conn.execute(
        """
        INSERT INTO moves (slug, name_ja, name_en, move_type, category)
        VALUES (?, ?, ?, 'normal', 'unknown')
        ON CONFLICT(slug) DO NOTHING
        """,
        (slug, move_name, move_name),
    )
    return int(conn.execute("SELECT id FROM moves WHERE slug = ?", (slug,)).fetchone()["id"])


def replace_guide_builds(
    conn: sqlite3.Connection,
    *,
    article_id: int,
    pokemon_form_id: int | None,
    pokemon_name_raw: str,
    builds: list[dict[str, Any]],
) -> int:
    inserted = 0
    for idx, build in enumerate(builds, start=1):
        display_order = int(build.get("display_order") or idx)
        build_form_id, ability_text = normalize_guide_build_for_storage(
            conn,
            pokemon_form_id=pokemon_form_id,
            pokemon_name_raw=pokemon_name_raw,
            build=build,
        )
        conn.execute(
            """
            INSERT INTO guide_builds (
              guide_article_id, pokemon_form_id, pokemon_name_raw, build_name, display_order,
              held_item_text, nature_text, ev_spread_text, ability_text, stats_text, summary_text, source_anchor
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                article_id,
                build_form_id,
                pokemon_name_raw,
                build.get("build_name"),
                display_order,
                build.get("held_item_text"),
                build.get("nature_text"),
                build.get("ev_spread_text"),
                ability_text,
                build.get("stats_text"),
                build.get("summary_text"),
                build.get("source_anchor"),
            ),
        )
        build_id = int(conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"])
        for move_order, move_name in enumerate(build.get("moves", []), start=1):
            move_id = ensure_move(conn, move_name)
            conn.execute(
                """
                INSERT INTO guide_build_moves (
                  guide_build_id, move_id, move_name_raw, display_order
                )
                VALUES (?, ?, ?, ?)
                """,
                (build_id, move_id, move_name, move_order),
            )
        inserted += 1
    return inserted
