from __future__ import annotations

import sqlite3
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from pokechamp_db.db import list_pokemon_name_prefix_results  # noqa: E402
from pokechamp_db.slug import kana_to_romaji, normalize_text, romaji_text_variants  # noqa: E402


def create_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE types (
          slug TEXT PRIMARY KEY,
          name_ja TEXT NOT NULL,
          name_en TEXT NOT NULL
        );
        CREATE TABLE pokemon_forms (
          id INTEGER PRIMARY KEY,
          species_slug TEXT NOT NULL,
          form_slug TEXT NOT NULL DEFAULT '',
          name_ja TEXT NOT NULL,
          name_en TEXT NOT NULL,
          type1 TEXT NOT NULL,
          type2 TEXT,
          is_mega INTEGER NOT NULL DEFAULT 0,
          is_champions_available INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE pokemon_aliases (
          id INTEGER PRIMARY KEY,
          pokemon_form_id INTEGER NOT NULL,
          alias_text TEXT NOT NULL,
          alias_normalized TEXT NOT NULL,
          alias_source TEXT NOT NULL
        );
        """
    )
    conn.executemany(
        """
        INSERT INTO types (slug, name_ja, name_en)
        VALUES (?, ?, ?)
        """,
        [
            ("dragon", "ドラゴン", "Dragon"),
            ("ground", "じめん", "Ground"),
            ("dark", "あく", "Dark"),
            ("steel", "はがね", "Steel"),
            ("fire", "ほのお", "Fire"),
            ("flying", "ひこう", "Flying"),
        ],
    )
    return conn


def add_form(
    conn: sqlite3.Connection,
    form_id: int,
    species_slug: str,
    form_slug: str,
    name_ja: str,
    name_en: str,
    type1: str,
    type2: str | None,
    aliases: list[str],
    *,
    is_mega: bool = False,
) -> None:
    conn.execute(
        """
        INSERT INTO pokemon_forms
          (id, species_slug, form_slug, name_ja, name_en, type1, type2, is_mega, is_champions_available)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
        """,
        (form_id, species_slug, form_slug, name_ja, name_en, type1, type2, int(is_mega)),
    )
    for alias in aliases:
        conn.execute(
            """
            INSERT INTO pokemon_aliases (pokemon_form_id, alias_text, alias_normalized, alias_source)
            VALUES (?, ?, ?, ?)
            """,
            (form_id, alias, normalize_text(alias), "form" if is_mega else "pokeapi"),
        )


class RomajiSearchTest(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = create_conn()
        add_form(
            self.conn,
            1,
            "garchomp",
            "",
            "ガブリアス",
            "Garchomp",
            "dragon",
            "ground",
            ["ガブリアス", "Garchomp"],
        )
        add_form(
            self.conn,
            2,
            "kingambit",
            "",
            "ドドゲザン",
            "Kingambit",
            "dark",
            "steel",
            ["ドドゲザン", "Kingambit"],
        )
        add_form(
            self.conn,
            3,
            "charizard",
            "mega-x",
            "リザードン",
            "Charizard",
            "fire",
            "dragon",
            ["メガリザードンX"],
            is_mega=True,
        )

    def tearDown(self) -> None:
        self.conn.close()

    def test_kana_to_romaji_handles_common_pokemon_name_patterns(self) -> None:
        self.assertEqual(kana_to_romaji("ガブリアス"), "gaburiasu")
        self.assertEqual(kana_to_romaji("ドドゲザン"), "dodogezan")
        self.assertEqual(kana_to_romaji("ハッサム"), "hassamu")
        self.assertEqual(
            set(romaji_text_variants("アーマーガア")),
            {"aamaagaa", "aamagaa", "amaagaa", "amagaa"},
        )

    def test_prefix_suggest_matches_japanese_name_romaji(self) -> None:
        results = list_pokemon_name_prefix_results(self.conn, "gabu")

        self.assertGreaterEqual(len(results), 1)
        self.assertEqual(results[0]["name_ja"], "ガブリアス")

    def test_prefix_suggest_matches_japanese_alias_romaji(self) -> None:
        results = list_pokemon_name_prefix_results(self.conn, "megariza")

        self.assertGreaterEqual(len(results), 1)
        self.assertEqual(results[0]["display_name_ja"], "メガリザードンX")

    def test_prefix_suggest_keeps_existing_english_match(self) -> None:
        results = list_pokemon_name_prefix_results(self.conn, "king")

        self.assertGreaterEqual(len(results), 1)
        self.assertEqual(results[0]["name_en"], "Kingambit")


if __name__ == "__main__":
    unittest.main()
