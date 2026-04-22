from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup

STAT_LABELS_JA = {
    "HP": "HP",
    "Atk": "こうげき",
    "Def": "ぼうぎょ",
    "SpA": "とくこう",
    "SpD": "とくぼう",
    "Spe": "すばやさ",
}


def _text_lines(html: str) -> list[str]:
    soup = BeautifulSoup(html, "lxml")
    text = soup.get_text("\n", strip=True)
    return [line.strip() for line in text.splitlines() if line.strip()]


def _after_prefix(lines: list[str], prefix: str) -> str | None:
    for idx, line in enumerate(lines):
        if line.lower().startswith(prefix.lower()):
            if ":" in line:
                tail = line.split(":", 1)[1].strip()
                if tail:
                    return tail
            if idx + 1 < len(lines):
                return lines[idx + 1]
    return None


def _extract_pokemon_name(article_title: str) -> str:
    title = (article_title or "").strip()
    match = re.match(r"^(.*?)\s+Movesets and Best Builds\b", title, flags=re.IGNORECASE)
    if match:
        return match.group(1).strip()

    cleaned = re.split(r"\s*[|｜]\s*", title, maxsplit=1)[0].strip()
    if cleaned:
        return cleaned
    return title


def _clean_text(text: str) -> str:
    return " ".join((text or "").split())


def _is_noise_text(text: str) -> bool:
    if not text:
        return True
    noise_prefixes = (
        "List of Contents",
        "Movesets and Best Builds",
        "Game8",
        "Pokemon Champions Walkthrough Team",
        "Enter our Best Team contest",
        "Damage Calc",
        "Guide Index",
        "Popular Articles",
        "Bookmark",
    )
    if any(text.startswith(prefix) for prefix in noise_prefixes):
        return True
    if text in {
        "Stats, Type, Ability and Weaknesses",
        "Strengths and Evaluation",
        "Best Builds",
        "Checks and Counters",
        "How to Make a Team",
        "Related Guides",
    }:
        return True
    return False


def extract_game8_sections(html: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "lxml")
    root = soup.select_one(".archive-style-wrapper") or soup.select_one(".p-archiveContent__main") or soup.body
    if root is None:
        return []

    sections: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    for tag in root.find_all(["h2", "h3", "p"]):
        text = _clean_text(tag.get_text(" ", strip=True))
        if _is_noise_text(text):
            continue

        if tag.name == "h2":
            current = {"title": text, "items": []}
            sections.append(current)
            continue

        if current is None:
            continue

        if tag.name == "h3":
            current["items"].append({"kind": "subheading", "text": text})
            continue

        if tag.name == "p":
            current["items"].append({"kind": "paragraph", "text": text})

    return [section for section in sections if section["items"]]


def _extract_build_summary_from_siblings(start_tag: Any) -> str | None:
    sibling = start_tag.find_next_sibling()
    while sibling is not None and sibling.name not in {"h2", "h3"}:
        if sibling.name == "p":
            text = _clean_text(sibling.get_text(" ", strip=True))
            if text and not _is_noise_text(text):
                return text
        sibling = sibling.find_next_sibling()
    return None


def _parse_build_table(table: Any, build_name: str, pokemon_name_raw: str, summary_text: str | None) -> dict[str, Any]:
    rows = table.find_all("tr")
    if len(rows) < 7:
        raise ValueError("unexpected Game8 build table structure")

    nature_cells = rows[0].find_all(["th", "td"])
    ability_cells = rows[1].find_all(["th", "td"])
    held_item_cells = rows[2].find_all(["th", "td"])
    stat_headers = [_clean_text(cell.get_text(" ", strip=True)) for cell in rows[3].find_all(["th", "td"])]
    stat_values = [_clean_text(cell.get_text(" ", strip=True)) for cell in rows[4].find_all(["th", "td"])]
    alloc_values = [_clean_text(cell.get_text(" ", strip=True)) for cell in rows[5].find_all(["th", "td"])]

    stat_summary_parts: list[str] = []
    alloc_parts: list[str] = []
    for label, stat_value, alloc_value in zip(stat_headers, stat_values, alloc_values):
        label_ja = STAT_LABELS_JA.get(label, label)
        if stat_value and stat_value != "-":
            stat_summary_parts.append(f"{label_ja}{stat_value}")
        if alloc_value and alloc_value not in {"-", "0"}:
            alloc_parts.append(f"{label_ja}+{alloc_value}")

    moves: list[str] = []
    in_moves = False
    for row in rows[6:]:
        row_text = _clean_text(row.get_text(" ", strip=True))
        if row_text == "Moves":
            in_moves = True
            continue
        if not in_moves:
            continue
        for cell in row.find_all("td"):
            if cell.get("colspan") != "6":
                continue
            move_name = _clean_text(cell.get_text(" ", strip=True))
            if move_name and move_name not in {build_name, pokemon_name_raw} and move_name not in moves:
                moves.append(move_name)

    return {
        "build_name": build_name,
        "held_item_text": _clean_text(held_item_cells[-1].get_text(" ", strip=True)) if held_item_cells else None,
        "nature_text": _clean_text(nature_cells[-1].get_text(" ", strip=True)) if nature_cells else None,
        "ev_spread_text": " / ".join(alloc_parts) if alloc_parts else None,
        "ability_text": _clean_text(ability_cells[-1].get_text(" ", strip=True)) if ability_cells else None,
        "moves": moves[:4],
        "summary_text": summary_text,
        "stats_text": " / ".join(stat_summary_parts) if stat_summary_parts else None,
    }


def extract_game8_builds(html: str, pokemon_name_raw: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "lxml")
    root = soup.select_one(".archive-style-wrapper") or soup.select_one(".p-archiveContent__main") or soup.body
    if root is None:
        return []

    best_builds_heading = root.find(id="hl_3")
    if best_builds_heading is None:
        best_builds_heading = root.find(
            lambda tag: tag.name == "h2" and "Best Builds" in _clean_text(tag.get_text(" ", strip=True))
        )
    if best_builds_heading is None:
        return []

    builds: list[dict[str, Any]] = []
    sibling = best_builds_heading.find_next_sibling()
    while sibling is not None:
        if sibling.name == "h2":
            break
        if sibling.name == "h3":
            build_name = _clean_text(sibling.get_text(" ", strip=True))
            scan = sibling.find_next_sibling()
            table = None
            while scan is not None and scan.name not in {"h2", "h3"}:
                if scan.name == "table":
                    table_text = _clean_text(scan.get_text(" ", strip=True))
                    if "Nature" in table_text and "Ability" in table_text and "Held Item" in table_text and "Moves" in table_text:
                        table = scan
                        break
                scan = scan.find_next_sibling()
            if table is not None:
                summary_text = _extract_build_summary_from_siblings(table)
                builds.append(_parse_build_table(table, build_name, pokemon_name_raw, summary_text))
        sibling = sibling.find_next_sibling()
    return builds


def parse_game8_article(html: str, source_url: str) -> dict[str, Any]:
    lines = _text_lines(html)
    article_title = next((line[2:].strip() for line in lines if line.startswith("# ")), None)
    if article_title is None:
        article_title = next((line for line in lines if "Movesets and Best Builds" in line), "Game8 Article")
    pokemon_name_raw = _extract_pokemon_name(article_title)
    if not pokemon_name_raw or pokemon_name_raw.lower().startswith("movesets and best builds"):
        pokemon_name_raw = article_title.split()[0]

    updated_at = None
    for line in lines:
        if "Last updated on:" in line:
            updated_at = line.split("Last updated on:", 1)[1].strip()
            break

    strengths_text = None
    weaknesses_text = None
    checks_text = None
    summary_text = None
    for idx, line in enumerate(lines):
        lower = line.lower()
        if "this is a guide to movesets and best builds" in lower:
            summary_text = line
        if "strengths and weaknesses" in lower and idx + 1 < len(lines):
            strengths_text = lines[idx + 1]
            if idx + 2 < len(lines):
                weaknesses_text = lines[idx + 2]
        if "checks and counters" in lower and idx + 1 < len(lines):
            checks_text = lines[idx + 1]

    builds: list[dict[str, Any]] = extract_game8_builds(html, pokemon_name_raw)
    if not builds:
        builds = []
    i = 0
    seen_build_names: set[str] = set()
    while i < len(lines) and not builds:
        line = lines[i]
        if line in {"Held Item", "Held Item:", "Nature", "Nature:", "EV Spread", "EV Spread:", "Moves", "Moves:"}:
            i += 1
            continue

        window = lines[i : i + 40]
        if (
            line
            and len(line) <= 80
            and line not in seen_build_names
            and "Held Item" in window
            and "Moves" in window
            and "Nature" in window
            and (
                (i + 1 < len(lines) and "★" in lines[i + 1])
                or (i + 2 < len(lines) and lines[i + 2] == line)
            )
            and not line.startswith("Incineroar ")
            and "Best Builds" not in line
            and "Alternate Builds" not in line
        ):
            seen_build_names.add(line)
            build_name = line
            held_item_text = _after_prefix(window, "Held Item")
            nature_text = _after_prefix(window, "Nature")
            ev_spread_text = _after_prefix(window, "EV Spread")
            ability_text = _after_prefix(window, "Ability")
            moves: list[str] = []
            j = i
            while j < min(len(lines), i + 80):
                if lines[j] == "Moves":
                    k = j + 1
                    while k < min(len(lines), j + 24):
                        candidate = lines[k]
                        if candidate.startswith("▶") or candidate.startswith("##") or candidate in {"Held Item", "Nature", "EV Spread"}:
                            break
                        if (
                            1 <= len(candidate) <= 40
                            and not candidate.startswith("Type")
                            and not candidate.startswith("Effect")
                            and not re.match(r"^(HP|Atk|Def|SpA|SpD|Spe|Total)$", candidate)
                            and not re.match(r"^\d+$", candidate)
                            and candidate != build_name
                            and candidate != "Incineroar"
                            and candidate.lower() not in {"moves", "build"}
                        ):
                            if candidate not in moves:
                                moves.append(candidate)
                        k += 1
                    break
                j += 1
            builds.append(
                {
                    "build_name": build_name,
                    "held_item_text": held_item_text,
                    "nature_text": nature_text,
                    "ev_spread_text": ev_spread_text,
                    "ability_text": ability_text,
                    "moves": moves[:4],
                    "summary_text": None,
                    "stats_text": None,
                }
            )
            i = j
        i += 1

    return {
        "pokemon_name_raw": pokemon_name_raw,
        "article_title": article_title,
        "source_url": source_url,
        "updated_at": updated_at,
        "summary_text": summary_text,
        "strengths_text": strengths_text,
        "weaknesses_text": weaknesses_text,
        "checks_text": checks_text,
        "builds": builds,
        "sections": extract_game8_sections(html),
    }
