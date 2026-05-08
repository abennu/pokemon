from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from app.main import annotate_battle_moves, effective_move_power, parse_stats_text  # noqa: E402
from pokechamp_db.team_store import parse_member_block  # noqa: E402


class BattleStatsParsingTest(unittest.TestCase):
    def test_parse_stats_text_accepts_kanji_attack_label(self) -> None:
        stats = parse_stats_text("HP 183 / 攻撃 182 / 防御 115 / 特攻 91 / 特防 105 / 素早さ 169")

        self.assertEqual(
            stats,
            {
                "hp": 183,
                "atk": 182,
                "def": 115,
                "spa": 91,
                "spd": 105,
                "spe": 169,
            },
        )

    def test_parse_member_block_accepts_parenthesized_display_stats_label(self) -> None:
        member = parse_member_block(
            "2. ゲンガー（メガゲンガー）",
            "\n".join(
                [
                    "- 表示ステータス（通常時）: `HP 137 / 攻撃 76 / 防御 80 / 特攻 182 / 特防 95 / 素早さ 178`",
                    "- 技:",
                    "  - `シャドーボール` (`24`)",
                ]
            ),
            "",
        )

        self.assertEqual(
            member["display_stats_text"],
            "HP 137 / 攻撃 76 / 防御 80 / 特攻 182 / 特防 95 / 素早さ 178",
        )

    def test_stored_power_adds_20_power_per_positive_stage(self) -> None:
        move = {"name": "アシストパワー", "power": 20}

        self.assertEqual(effective_move_power(move, positive_stage_total=0), 20)
        self.assertEqual(effective_move_power(move, positive_stage_total=1), 40)
        self.assertEqual(effective_move_power(move, positive_stage_total=2), 60)

    def test_non_stored_power_ignores_positive_stage_total(self) -> None:
        move = {"name": "ムーンフォース", "power": 95}

        self.assertEqual(effective_move_power(move, positive_stage_total=2), 95)

    def test_stored_power_move_card_damage_is_marked_variable(self) -> None:
        moves = [
            {
                "name": "アシストパワー",
                "power": 20,
                "category": "special",
                "move_type": "psychic",
                "power_formula": "stored_power",
            }
        ]

        annotated = annotate_battle_moves(
            moves,
            build_stats_text="HP 202 / こうげき 90 / ぼうぎょ 159 / とくこう 155 / とくぼう 132 / すばやさ 90",
            attacker_types={"fairy"},
        )

        self.assertIsNone(annotated[0]["damage_value"])
        self.assertEqual(annotated[0]["damage_text"], "変動")


if __name__ == "__main__":
    unittest.main()
