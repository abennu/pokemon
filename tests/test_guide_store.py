from __future__ import annotations

import sqlite3
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from pokechamp_db.guide_store import replace_guide_builds  # noqa: E402


def create_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE pokemon_forms (
          id INTEGER PRIMARY KEY,
          species_slug TEXT NOT NULL,
          form_slug TEXT NOT NULL DEFAULT '',
          name_ja TEXT NOT NULL,
          name_en TEXT NOT NULL,
          is_mega INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE pokemon_aliases (
          pokemon_form_id INTEGER NOT NULL,
          alias_text TEXT NOT NULL,
          alias_source TEXT NOT NULL
        );
        CREATE TABLE abilities (
          id INTEGER PRIMARY KEY,
          slug TEXT NOT NULL,
          name_ja TEXT NOT NULL,
          name_en TEXT NOT NULL
        );
        CREATE TABLE pokemon_abilities (
          pokemon_form_id INTEGER NOT NULL,
          ability_id INTEGER NOT NULL,
          slot TEXT NOT NULL
        );
        CREATE TABLE guide_builds (
          id INTEGER PRIMARY KEY,
          guide_article_id INTEGER NOT NULL,
          pokemon_form_id INTEGER,
          pokemon_name_raw TEXT NOT NULL,
          build_name TEXT,
          display_order INTEGER NOT NULL,
          held_item_text TEXT,
          nature_text TEXT,
          ev_spread_text TEXT,
          ability_text TEXT,
          stats_text TEXT,
          summary_text TEXT,
          source_anchor TEXT
        );
        """
    )
    return conn


def add_form(
    conn: sqlite3.Connection,
    form_id: int,
    species_slug: str,
    form_slug: str,
    name_ja: str,
    name_en: str,
    aliases: list[str],
    *,
    is_mega: bool = False,
) -> None:
    conn.execute(
        """
        INSERT INTO pokemon_forms (id, species_slug, form_slug, name_ja, name_en, is_mega)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (form_id, species_slug, form_slug, name_ja, name_en, int(is_mega)),
    )
    for alias in aliases:
        conn.execute(
            """
            INSERT INTO pokemon_aliases (pokemon_form_id, alias_text, alias_source)
            VALUES (?, ?, ?)
            """,
            (form_id, alias, "form" if is_mega else "pokeapi"),
        )


def add_ability(conn: sqlite3.Connection, ability_id: int, slug: str, name_ja: str, name_en: str) -> None:
    conn.execute(
        """
        INSERT INTO abilities (id, slug, name_ja, name_en)
        VALUES (?, ?, ?, ?)
        """,
        (ability_id, slug, name_ja, name_en),
    )


def add_form_ability(conn: sqlite3.Connection, form_id: int, ability_id: int) -> None:
    conn.execute(
        """
        INSERT INTO pokemon_abilities (pokemon_form_id, ability_id, slot)
        VALUES (?, ?, 'ability1')
        """,
        (form_id, ability_id),
    )


class GuideStoreMegaAbilityTest(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = create_conn()
        add_ability(self.conn, 1, "inner-focus", "せいしんりょく", "Inner Focus")
        add_ability(self.conn, 2, "adaptability", "てきおうりょく", "Adaptability")
        add_ability(self.conn, 3, "blaze", "もうか", "Blaze")
        add_ability(self.conn, 4, "drought", "ひでり", "Drought")
        add_ability(self.conn, 5, "tough-claws", "かたいツメ", "Tough Claws")
        add_ability(self.conn, 6, "overgrow", "しんりょく", "Overgrow")
        add_ability(self.conn, 7, "mega-sol", "メガソーラー", "Mega Sol")

        add_form(self.conn, 1, "lucario", "", "ルカリオ", "Lucario", ["Lucario", "ルカリオ"])
        add_form(
            self.conn,
            2,
            "lucario",
            "mega",
            "ルカリオ",
            "Lucario",
            ["Mega Lucario", "メガルカリオ"],
            is_mega=True,
        )
        add_form(self.conn, 3, "charizard", "", "リザードン", "Charizard", ["Charizard", "リザードン"])
        add_form(
            self.conn,
            4,
            "charizard",
            "mega-x",
            "リザードン",
            "Charizard",
            ["Mega Charizard X", "メガリザードンX"],
            is_mega=True,
        )
        add_form(
            self.conn,
            5,
            "charizard",
            "mega-y",
            "リザードン",
            "Charizard",
            ["Mega Charizard Y", "メガリザードンY"],
            is_mega=True,
        )
        add_form(self.conn, 6, "meganium", "", "メガニウム", "Meganium", ["Meganium", "メガニウム"])
        add_form(
            self.conn,
            7,
            "meganium",
            "mega",
            "メガニウム",
            "Meganium",
            ["Mega Meganium", "メガメガニウム"],
            is_mega=True,
        )
        self.conn.execute(
            """
            INSERT INTO pokemon_aliases (pokemon_form_id, alias_text, alias_source)
            VALUES (7, 'メガニウム', 'pokeapi')
            """
        )

        add_form_ability(self.conn, 2, 2)
        add_form_ability(self.conn, 4, 5)
        add_form_ability(self.conn, 5, 4)
        add_form_ability(self.conn, 6, 6)
        add_form_ability(self.conn, 7, 7)

    def latest_build(self) -> sqlite3.Row:
        return self.conn.execute(
            """
            SELECT pokemon_form_id, ability_text
            FROM guide_builds
            ORDER BY id DESC
            LIMIT 1
            """
        ).fetchone()

    def test_existing_mega_article_uses_post_mega_ability(self) -> None:
        replace_guide_builds(
            self.conn,
            article_id=1,
            pokemon_form_id=2,
            pokemon_name_raw="メガルカリオ",
            builds=[
                {
                    "build_name": "物理積みエース型",
                    "held_item_text": "ルカリオナイト",
                    "ability_text": "せいしんりょく",
                }
            ],
        )

        row = self.latest_build()
        self.assertEqual(row["pokemon_form_id"], 2)
        self.assertEqual(row["ability_text"], "てきおうりょく")

    def test_base_article_mega_y_build_resolves_to_mega_y(self) -> None:
        replace_guide_builds(
            self.conn,
            article_id=2,
            pokemon_form_id=3,
            pokemon_name_raw="Charizard",
            builds=[
                {
                    "build_name": "Mega Charizard Y Drought Wallbreaker",
                    "held_item_text": "Charizardite Y",
                    "ability_text": "Blaze",
                }
            ],
        )

        row = self.latest_build()
        self.assertEqual(row["pokemon_form_id"], 5)
        self.assertEqual(row["ability_text"], "ひでり")

    def test_meganium_name_does_not_count_as_mega_build(self) -> None:
        replace_guide_builds(
            self.conn,
            article_id=3,
            pokemon_form_id=6,
            pokemon_name_raw="メガニウム",
            builds=[
                {
                    "build_name": "サポート型",
                    "held_item_text": "Leftovers",
                    "ability_text": "Overgrow",
                }
            ],
        )

        row = self.latest_build()
        self.assertEqual(row["pokemon_form_id"], 6)
        self.assertEqual(row["ability_text"], "しんりょく")

    def test_mega_meganium_build_resolves_from_item_and_name(self) -> None:
        replace_guide_builds(
            self.conn,
            article_id=4,
            pokemon_form_id=6,
            pokemon_name_raw="Meganium",
            builds=[
                {
                    "build_name": "Singles Mega Meganium",
                    "held_item_text": "Meganiumite",
                    "ability_text": "Mega Sol",
                }
            ],
        )

        row = self.latest_build()
        self.assertEqual(row["pokemon_form_id"], 7)
        self.assertEqual(row["ability_text"], "メガソーラー")


if __name__ == "__main__":
    unittest.main()
