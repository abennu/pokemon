from __future__ import annotations

import hashlib
import re
import sqlite3
from pathlib import Path
from typing import Any

from .db import fetchall_dicts, find_pokemon_form_id
from .slug import normalize_text, slugify_simple

TEAM_DIRECTORY_GLOB = "ポケモンの構成*"
TEAM_MEMBER_HEADING_RE = re.compile(r"^(?P<slot>\d+)\.\s+(?P<name>.+)$")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
REVIEW_STEM_RE = re.compile(r"^review_(\d{4}-\d{2}-\d{2})(?:_(\d{2})-(\d{2})-(\d{2}))?$")

ISSUE_SECTION_TITLES = {
    "問題点",
    "悪かった点",
    "負け筋",
    "対応にミスった場面",
    "苦戦した局面",
    "負けたときの主因",
    "苦戦したポケモン",
    "苦戦したタイプ・特性・ギミック",
    "構築全体の弱点",
}
IMPROVEMENT_SECTION_TITLES = {
    "改善点",
    "今後の基本対策",
    "実戦用テンプレ",
    "対面ごとの行動指針",
    "次回の録画改善",
    "一言メモ",
}
GOOD_SECTION_TITLES = {
    "良かった点",
}

DOCUMENT_TYPE_LABELS = {
    "overview": "構築概要",
    "battle_review": "バトルレビュー",
    "cumulative_notes": "累積課題",
    "matchup_memo": "対面メモ",
    "note": "メモ",
}


def document_type_label(document_type: Any) -> str:
    return DOCUMENT_TYPE_LABELS.get(str(document_type or ""), "メモ")


def _trim_lines(lines: list[str]) -> list[str]:
    start = 0
    end = len(lines)
    while start < end and not lines[start].strip():
        start += 1
    while end > start and not lines[end - 1].strip():
        end -= 1
    return lines[start:end]


def collapse_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def first_paragraph(text: str) -> str:
    for block in re.split(r"\n\s*\n", text or ""):
        collapsed = collapse_whitespace(block)
        if collapsed:
            return collapsed
    return ""


def stable_ascii_slug(text: str, prefix: str) -> str:
    slug = slugify_simple(text)
    if slug and slug != "unknown":
        return slug
    digest = hashlib.sha1(normalize_text(text).encode("utf-8")).hexdigest()[:10]
    return f"{prefix}-{digest}"


def build_team_slug(folder_name: str) -> str:
    match = re.search(r"(\d+)$", folder_name)
    if match:
        return f"team-{int(match.group(1))}"
    return stable_ascii_slug(folder_name, "team")


def build_document_slug(path: Path, document_type: str, title: str) -> str:
    stem = path.stem
    if document_type == "overview":
        return "overview"
    if stem.startswith("review_"):
        return stem.replace("_", "-")
    return stable_ascii_slug(stem or title, document_type.replace("_", "-"))


def relative_workspace_path(path: Path, workspace_root: Path) -> str:
    return path.resolve().relative_to(workspace_root.resolve()).as_posix()


def resolve_document_asset_path(source_path: Path, raw_path: str, workspace_root: Path) -> str:
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = source_path.parent / candidate
    return relative_workspace_path(candidate, workspace_root)


def extract_title(markdown: str, fallback: str) -> str:
    for line in markdown.splitlines():
        match = HEADING_RE.match(line)
        if match and len(match.group(1)) == 1:
            return match.group(2).strip()
    return fallback


def parse_markdown_outline(markdown: str) -> list[dict[str, Any]]:
    sections: list[dict[str, Any]] = []
    current_h2: dict[str, Any] | None = None
    current_h3: dict[str, Any] | None = None
    h2_lines: list[str] = []
    h3_lines: list[str] = []

    def flush_h3() -> None:
        nonlocal current_h3, h3_lines
        if current_h2 is None or current_h3 is None:
            return
        current_h3["body"] = "\n".join(_trim_lines(h3_lines)).strip()
        current_h2["children"].append(current_h3)
        current_h3 = None
        h3_lines = []

    def flush_h2() -> None:
        nonlocal current_h2, h2_lines
        if current_h2 is None:
            return
        current_h2["body"] = "\n".join(_trim_lines(h2_lines)).strip()
        sections.append(current_h2)
        current_h2 = None
        h2_lines = []

    for raw_line in markdown.splitlines():
        line = raw_line.rstrip()
        match = HEADING_RE.match(line)
        if match:
            level = len(match.group(1))
            title = match.group(2).strip()
            if level == 2:
                flush_h3()
                flush_h2()
                current_h2 = {"title": title, "body": "", "children": []}
                continue
            if level == 3 and current_h2 is not None:
                flush_h3()
                current_h3 = {"title": title, "body": ""}
                continue
        if current_h3 is not None:
            h3_lines.append(raw_line)
        elif current_h2 is not None:
            h2_lines.append(raw_line)

    flush_h3()
    flush_h2()
    return sections


def outline_section_body(outline: list[dict[str, Any]], title: str) -> str:
    for section in outline:
        if section["title"] == title:
            return str(section["body"] or "").strip()
    return ""


def extract_points_from_body(body: str, limit: int = 0) -> list[str]:
    points: list[str] = []
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith("- "):
            points.append(collapse_whitespace(stripped[2:]))
        elif re.match(r"^\d+\.\s+", stripped):
            points.append(collapse_whitespace(re.sub(r"^\d+\.\s+", "", stripped)))
    if not points:
        paragraph = first_paragraph(body)
        if paragraph:
            points = [paragraph]
    return points[:limit] if limit > 0 else points


def collect_outline_highlights(
    outline: list[dict[str, Any]],
    section_titles: set[str],
    *,
    limit: int = 6,
) -> list[dict[str, str]]:
    highlights: list[dict[str, str]] = []
    for section in outline:
        if section["title"] not in section_titles:
            continue
        if section["children"]:
            for child in section["children"]:
                body = first_paragraph(str(child["body"] or "")) or collapse_whitespace(str(child["body"] or ""))
                if not body:
                    continue
                highlights.append(
                    {
                        "section_title": section["title"],
                        "title": child["title"],
                        "body": body,
                    }
                )
                if len(highlights) >= limit:
                    return highlights
            continue
        for point in extract_points_from_body(str(section["body"] or ""), limit=limit - len(highlights)):
            highlights.append(
                {
                    "section_title": section["title"],
                    "title": section["title"],
                    "body": point,
                }
            )
            if len(highlights) >= limit:
                return highlights
    return highlights


def enrich_document_row(row: dict[str, Any], assets: list[dict[str, Any]]) -> dict[str, Any]:
    outline = parse_markdown_outline(str(row.get("raw_markdown") or ""))
    row["assets"] = assets
    row["outline"] = outline
    row["issues"] = collect_outline_highlights(outline, ISSUE_SECTION_TITLES, limit=4)
    row["improvements"] = collect_outline_highlights(outline, IMPROVEMENT_SECTION_TITLES, limit=4)
    row["good_points"] = collect_outline_highlights(outline, GOOD_SECTION_TITLES, limit=3)
    return row


def member_field_value(fields: dict[str, str], label: str) -> str | None:
    value = fields.get(label)
    if value is not None:
        return value
    for field_label, field_value in fields.items():
        if field_label.startswith(f"{label}（") or field_label.startswith(f"{label}("):
            return field_value
    return None


def parse_member_block(title: str, body: str, notes_text: str) -> dict[str, Any]:
    match = TEAM_MEMBER_HEADING_RE.match(title)
    if match is None:
        raise ValueError(f"Unexpected member heading: {title}")

    fields: dict[str, str] = {}
    moves: list[dict[str, str | None]] = []
    in_moves = False
    for raw_line in body.splitlines():
        line = raw_line.rstrip()
        move_match = re.match(r"^\s*-\s+`([^`]+)`(?:\s+\(`([^`]+)`\))?", line)
        if in_moves and move_match:
            moves.append({"move_name_raw": move_match.group(1).strip(), "pp_text": (move_match.group(2) or "").strip() or None})
            continue
        if line.strip().startswith("- 技:"):
            in_moves = True
            continue
        if line.strip() and not line.startswith("  - "):
            in_moves = False
        field_match = re.match(r"^- ([^:]+):\s*(.+)$", line)
        if field_match:
            value = field_match.group(2).strip()
            if value.startswith("`") and value.endswith("`") and len(value) >= 2:
                value = value[1:-1]
            fields[field_match.group(1).strip()] = value.strip()

    return {
        "slot_no": int(match.group("slot")),
        "pokemon_name_raw": match.group("name").strip(),
        "image_path": fields.get("画像"),
        "held_item_text": fields.get("持ち物"),
        "nature_text": fields.get("性格"),
        "ability_text": fields.get("特性"),
        "base_stats_text": member_field_value(fields, "種族値"),
        "display_stats_text": member_field_value(fields, "表示ステータス"),
        "right_value_text": fields.get("右端表示値"),
        "notes_text": notes_text.strip(),
        "moves": moves,
        "raw_markdown": f"## {title}\n{body}".strip(),
    }


def parse_team_readme(markdown: str) -> dict[str, Any]:
    outline = parse_markdown_outline(markdown)
    member_notes: dict[str, str] = {}
    for section in outline:
        if section["title"] != "個別メモ":
            continue
        for child in section["children"]:
            member_notes[normalize_text(child["title"])] = str(child["body"] or "").strip()

    members: list[dict[str, Any]] = []
    for section in outline:
        if not TEAM_MEMBER_HEADING_RE.match(section["title"]):
            continue
        member_match = TEAM_MEMBER_HEADING_RE.match(section["title"])
        assert member_match is not None
        member_name = member_match.group("name").strip()
        members.append(parse_member_block(section["title"], str(section["body"] or ""), member_notes.get(normalize_text(member_name), "")))

    return {
        "outline": outline,
        "members": sorted(members, key=lambda row: int(row["slot_no"])),
        "summary_text": outline_section_body(outline, "構築全体の整理"),
        "change_notes_text": outline_section_body(outline, "構築1からの主な変化"),
        "selection_notes_text": outline_section_body(outline, "選出パターン"),
        "synergy_notes_text": outline_section_body(outline, "相性補完"),
        "weakness_notes_text": outline_section_body(outline, "構築全体の弱点"),
        "gameplay_notes_text": outline_section_body(outline, "基本的な立ち回り"),
    }


def detect_document_type(path: Path) -> str:
    if path.name == "README.md":
        return "overview"
    if path.parent.name == "battle_logs":
        return "battle_review"
    if "累積課題" in path.stem:
        return "cumulative_notes"
    if path.stem.startswith("対面メモ"):
        return "matchup_memo"
    return "note"


def parse_target_assets(markdown_outline: list[dict[str, Any]]) -> tuple[list[str], str | None, str | None]:
    target_body = outline_section_body(markdown_outline, "対象動画")
    movies: list[str] = []
    duration: str | None = None
    review_frame: str | None = None
    if not target_body:
        return movies, duration, review_frame
    for line in target_body.splitlines():
        stripped = line.strip()
        movie_match = re.match(r"^- `([^`]+)`$", stripped)
        if movie_match:
            movies.append(movie_match.group(1).strip())
            continue
        duration_match = re.match(r"^- 動画長:\s*`([^`]+)`$", stripped)
        if duration_match:
            duration = duration_match.group(1).strip()
            continue
        frame_match = re.match(r"^- 確認用フレーム:\s*`([^`]+)`$", stripped)
        if frame_match:
            review_frame = frame_match.group(1).strip()
    return movies, duration, review_frame


def derive_battle_at(path: Path) -> str | None:
    match = REVIEW_STEM_RE.match(path.stem)
    if match is None:
        return None
    date_text = match.group(1)
    if match.group(2):
        return f"{date_text} {match.group(2)}:{match.group(3)}:{match.group(4)}"
    return date_text


def derive_opponent_label(path: Path, title: str) -> str | None:
    if title.startswith("対面メモ:"):
        return title.split(":", 1)[1].strip()
    if path.stem.startswith("対面メモ_"):
        return path.stem.split("_", 1)[1].replace("_", " ").strip()
    return None


def lookup_move_id(conn: sqlite3.Connection, move_name: str) -> int | None:
    name = (move_name or "").strip()
    if not name:
        return None
    row = conn.execute(
        """
        SELECT id
        FROM moves
        WHERE name_ja = ? OR lower(name_en) = lower(?)
        ORDER BY id ASC
        LIMIT 1
        """,
        (name, name),
    ).fetchone()
    return int(row["id"]) if row is not None else None


def list_team_directories(workspace_root: Path) -> list[Path]:
    return sorted(
        [path for path in workspace_root.glob(TEAM_DIRECTORY_GLOB) if path.is_dir() and (path / "README.md").exists()],
        key=lambda path: build_team_slug(path.name),
    )


def sync_local_team_data(conn: sqlite3.Connection, workspace_root: str | Path) -> dict[str, int]:
    workspace_path = Path(workspace_root).resolve()
    team_dirs = list_team_directories(workspace_path)
    seen_team_slugs: list[str] = []

    for team_dir in team_dirs:
        slug = build_team_slug(team_dir.name)
        seen_team_slugs.append(slug)
        readme_path = team_dir / "README.md"
        readme_text = readme_path.read_text(encoding="utf-8")
        parsed_readme = parse_team_readme(readme_text)
        readme_source_path = relative_workspace_path(readme_path, workspace_path)

        conn.execute(
            """
            INSERT INTO team_builds (
              slug, name, source_folder, readme_source_path, summary_text,
              change_notes_text, selection_notes_text, synergy_notes_text,
              weakness_notes_text, gameplay_notes_text, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(slug) DO UPDATE SET
              name = excluded.name,
              source_folder = excluded.source_folder,
              readme_source_path = excluded.readme_source_path,
              summary_text = excluded.summary_text,
              change_notes_text = excluded.change_notes_text,
              selection_notes_text = excluded.selection_notes_text,
              synergy_notes_text = excluded.synergy_notes_text,
              weakness_notes_text = excluded.weakness_notes_text,
              gameplay_notes_text = excluded.gameplay_notes_text,
              updated_at = CURRENT_TIMESTAMP
            """,
            (
                slug,
                team_dir.name,
                relative_workspace_path(team_dir, workspace_path),
                readme_source_path,
                parsed_readme["summary_text"],
                parsed_readme["change_notes_text"],
                parsed_readme["selection_notes_text"],
                parsed_readme["synergy_notes_text"],
                parsed_readme["weakness_notes_text"],
                parsed_readme["gameplay_notes_text"],
            ),
        )
        team_row = conn.execute("SELECT id FROM team_builds WHERE slug = ?", (slug,)).fetchone()
        if team_row is None:
            raise RuntimeError(f"Failed to load team_build row for slug={slug}")
        team_build_id = int(team_row["id"])

        conn.execute("DELETE FROM team_build_documents WHERE team_build_id = ?", (team_build_id,))
        conn.execute("DELETE FROM team_build_members WHERE team_build_id = ?", (team_build_id,))

        overview_title = extract_title(readme_text, team_dir.name)
        conn.execute(
            """
            INSERT INTO team_build_documents (
              team_build_id, document_type, slug, title, source_path,
              summary_text, raw_markdown, source_modified_at, updated_at
            )
            VALUES (?, 'overview', 'overview', ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """,
            (
                team_build_id,
                overview_title,
                readme_source_path,
                first_paragraph(parsed_readme["summary_text"]),
                readme_text,
                readme_path.stat().st_mtime_ns,
            ),
        )

        for member in parsed_readme["members"]:
            image_path = member["image_path"]
            image_source = None
            if image_path:
                image_source = relative_workspace_path(team_dir / image_path, workspace_path)
            pokemon_form_id = find_pokemon_form_id(conn, str(member["pokemon_name_raw"]))
            cursor = conn.execute(
                """
                INSERT INTO team_build_members (
                  team_build_id, slot_no, pokemon_form_id, pokemon_name_raw, image_path,
                  held_item_text, nature_text, ability_text, base_stats_text,
                  display_stats_text, right_value_text, notes_text, raw_markdown
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    team_build_id,
                    int(member["slot_no"]),
                    pokemon_form_id,
                    member["pokemon_name_raw"],
                    image_source,
                    member["held_item_text"],
                    member["nature_text"],
                    member["ability_text"],
                    member["base_stats_text"],
                    member["display_stats_text"],
                    member["right_value_text"],
                    member["notes_text"],
                    member["raw_markdown"],
                ),
            )
            member_id = int(cursor.lastrowid)
            for index, move in enumerate(member["moves"]):
                conn.execute(
                    """
                    INSERT INTO team_build_member_moves (
                      team_build_member_id, move_id, move_name_raw, pp_text, display_order
                    )
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        member_id,
                        lookup_move_id(conn, str(move["move_name_raw"])),
                        move["move_name_raw"],
                        move["pp_text"],
                        index,
                    ),
                )

        markdown_files = sorted(path for path in team_dir.glob("*.md") if path.name != "README.md")
        battle_log_dir = team_dir / "battle_logs"
        if battle_log_dir.exists():
            markdown_files.extend(sorted(path for path in battle_log_dir.glob("*.md")))

        for markdown_path in markdown_files:
            markdown_text = markdown_path.read_text(encoding="utf-8")
            document_type = detect_document_type(markdown_path)
            title = extract_title(markdown_text, markdown_path.stem)
            outline = parse_markdown_outline(markdown_text)
            movies, duration, review_frame = parse_target_assets(outline)
            summary_candidates = [
                outline_section_body(outline, "先に結論"),
                outline_section_body(outline, "構築全体の整理"),
                markdown_text,
            ]
            summary_text = ""
            for candidate in summary_candidates:
                summary_text = first_paragraph(candidate)
                if summary_text:
                    break
            cursor = conn.execute(
                """
                INSERT INTO team_build_documents (
                  team_build_id, document_type, slug, title, source_path,
                  summary_text, opponent_label, battle_at, battle_duration_text,
                  review_frame_path, source_modified_at, raw_markdown, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """,
                (
                    team_build_id,
                    document_type,
                    build_document_slug(markdown_path, document_type, title),
                    title,
                    relative_workspace_path(markdown_path, workspace_path),
                    summary_text,
                    derive_opponent_label(markdown_path, title),
                    derive_battle_at(markdown_path),
                    duration,
                    (
                        resolve_document_asset_path(markdown_path, review_frame, workspace_path)
                        if review_frame
                        else None
                    ),
                    markdown_path.stat().st_mtime_ns,
                    markdown_text,
                ),
            )
            document_id = int(cursor.lastrowid)

            for index, movie in enumerate(movies):
                conn.execute(
                    """
                    INSERT INTO team_build_document_assets (document_id, asset_type, asset_path, label, display_order)
                    VALUES (?, 'movie', ?, ?, ?)
                    """,
                    (
                        document_id,
                        resolve_document_asset_path(markdown_path, movie, workspace_path),
                        Path(movie).name,
                        index,
                    ),
                )
            if review_frame:
                review_frame_label = Path(review_frame.rstrip("/")).name
                if Path(review_frame_label).suffix:
                    conn.execute(
                        """
                        INSERT INTO team_build_document_assets (document_id, asset_type, asset_path, label, display_order)
                        VALUES (?, 'review_frame', ?, ?, ?)
                        """,
                        (
                            document_id,
                            resolve_document_asset_path(markdown_path, review_frame, workspace_path),
                            review_frame_label,
                            len(movies),
                        ),
                    )

    if seen_team_slugs:
        placeholders = ", ".join("?" for _ in seen_team_slugs)
        conn.execute(
            f"DELETE FROM team_builds WHERE slug NOT IN ({placeholders})",
            tuple(seen_team_slugs),
        )
    else:
        conn.execute("DELETE FROM team_builds")

    conn.commit()
    counts = {
        "team_builds": int(conn.execute("SELECT COUNT(*) AS c FROM team_builds").fetchone()["c"]),
        "team_build_documents": int(conn.execute("SELECT COUNT(*) AS c FROM team_build_documents").fetchone()["c"]),
        "team_build_members": int(conn.execute("SELECT COUNT(*) AS c FROM team_build_members").fetchone()["c"]),
    }
    return counts


def list_team_builds(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return fetchall_dicts(
        conn,
        """
        SELECT tb.*,
               (SELECT COUNT(*) FROM team_build_members tm WHERE tm.team_build_id = tb.id) AS member_count,
               (SELECT COUNT(*) FROM team_build_documents td WHERE td.team_build_id = tb.id AND td.document_type = 'battle_review') AS battle_review_count,
               (SELECT COUNT(*) FROM team_build_documents td WHERE td.team_build_id = tb.id AND td.document_type IN ('cumulative_notes', 'matchup_memo', 'note')) AS note_count,
               (SELECT MAX(COALESCE(td.battle_at, td.source_modified_at)) FROM team_build_documents td WHERE td.team_build_id = tb.id AND td.document_type = 'battle_review') AS latest_battle_at
        FROM team_builds tb
        ORDER BY tb.name ASC
        """,
    )


def get_team_build(conn: sqlite3.Connection, team_slug: str) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT tb.*,
               (SELECT COUNT(*) FROM team_build_members tm WHERE tm.team_build_id = tb.id) AS member_count,
               (SELECT COUNT(*) FROM team_build_documents td WHERE td.team_build_id = tb.id AND td.document_type = 'battle_review') AS battle_review_count,
               (SELECT COUNT(*) FROM team_build_documents td WHERE td.team_build_id = tb.id AND td.document_type IN ('cumulative_notes', 'matchup_memo', 'note')) AS note_count
        FROM team_builds tb
        WHERE tb.slug = ?
        """,
        (team_slug,),
    ).fetchone()
    return dict(row) if row is not None else None


def list_team_build_members(conn: sqlite3.Connection, team_build_id: int) -> list[dict[str, Any]]:
    members = fetchall_dicts(
        conn,
        """
        SELECT tm.*,
               pf.name_ja AS pokemon_name_ja,
               pf.name_en AS pokemon_name_en
        FROM team_build_members tm
        LEFT JOIN pokemon_forms pf ON pf.id = tm.pokemon_form_id
        WHERE tm.team_build_id = ?
        ORDER BY tm.slot_no ASC
        """,
        (team_build_id,),
    )
    move_rows = fetchall_dicts(
        conn,
        """
        SELECT tmm.team_build_member_id,
               tmm.move_name_raw,
               tmm.pp_text,
               tmm.display_order,
               m.name_ja,
               m.name_en
        FROM team_build_member_moves tmm
        LEFT JOIN moves m ON m.id = tmm.move_id
        WHERE tmm.team_build_member_id IN (
          SELECT id FROM team_build_members WHERE team_build_id = ?
        )
        ORDER BY tmm.team_build_member_id ASC, tmm.display_order ASC
        """,
        (team_build_id,),
    )
    moves_by_member: dict[int, list[dict[str, Any]]] = {}
    for row in move_rows:
        moves_by_member.setdefault(int(row["team_build_member_id"]), []).append(row)
    for member in members:
        member["moves"] = moves_by_member.get(int(member["id"]), [])
    return members


def _fetch_document_assets(conn: sqlite3.Connection, document_ids: list[int]) -> dict[int, list[dict[str, Any]]]:
    if not document_ids:
        return {}
    placeholders = ", ".join("?" for _ in document_ids)
    rows = fetchall_dicts(
        conn,
        f"""
        SELECT *
        FROM team_build_document_assets
        WHERE document_id IN ({placeholders})
        ORDER BY document_id ASC, display_order ASC, id ASC
        """,
        tuple(document_ids),
    )
    grouped: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(int(row["document_id"]), []).append(row)
    return grouped


def list_team_build_documents(
    conn: sqlite3.Connection,
    team_build_id: int,
    *,
    document_type: str | None = None,
) -> list[dict[str, Any]]:
    where = "WHERE td.team_build_id = ?"
    params: list[Any] = [team_build_id]
    if document_type:
        where += " AND td.document_type = ?"
        params.append(document_type)
    rows = fetchall_dicts(
        conn,
        f"""
        SELECT td.*
        FROM team_build_documents td
        {where}
        ORDER BY
          CASE td.document_type
            WHEN 'overview' THEN 0
            WHEN 'cumulative_notes' THEN 1
            WHEN 'matchup_memo' THEN 2
            WHEN 'battle_review' THEN 3
            ELSE 4
          END,
          COALESCE(td.battle_at, td.source_modified_at) DESC,
          td.title ASC
        """,
        tuple(params),
    )
    assets_by_document = _fetch_document_assets(conn, [int(row["id"]) for row in rows])
    return [enrich_document_row(row, assets_by_document.get(int(row["id"]), [])) for row in rows]


def get_team_build_document(
    conn: sqlite3.Connection,
    team_build_id: int,
    document_slug: str,
) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT *
        FROM team_build_documents
        WHERE team_build_id = ? AND slug = ?
        LIMIT 1
        """,
        (team_build_id, document_slug),
    ).fetchone()
    if row is None:
        return None
    row_dict = dict(row)
    assets_by_document = _fetch_document_assets(conn, [int(row_dict["id"])])
    return enrich_document_row(row_dict, assets_by_document.get(int(row_dict["id"]), []))


def list_recent_team_documents(
    conn: sqlite3.Connection,
    *,
    document_type: str | None = None,
    limit: int = 8,
) -> list[dict[str, Any]]:
    where = ""
    params: list[Any] = []
    if document_type:
        where = "WHERE td.document_type = ?"
        params.append(document_type)
    rows = fetchall_dicts(
        conn,
        f"""
        SELECT td.*, tb.slug AS team_slug, tb.name AS team_name
        FROM team_build_documents td
        JOIN team_builds tb ON tb.id = td.team_build_id
        {where}
        ORDER BY COALESCE(td.battle_at, td.source_modified_at) DESC, td.id DESC
        LIMIT ?
        """,
        tuple([*params, limit]),
    )
    assets_by_document = _fetch_document_assets(conn, [int(row["id"]) for row in rows])
    return [enrich_document_row(row, assets_by_document.get(int(row["id"]), [])) for row in rows]
