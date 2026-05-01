from __future__ import annotations

import sqlite3
from typing import Any

from .db import find_pokemon_form_id, get_source_id
from .slug import slugify_simple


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
                pokemon_form_id,
                pokemon_name_raw,
                build.get("build_name"),
                display_order,
                build.get("held_item_text"),
                build.get("nature_text"),
                build.get("ev_spread_text"),
                localize_ability_text(conn, build.get("ability_text")),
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
