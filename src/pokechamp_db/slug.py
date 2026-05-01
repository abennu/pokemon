from __future__ import annotations

import re
import unicodedata

FORM_SUFFIXES = {
    "mega",
    "mega-x",
    "mega-y",
    "gmax",
    "alola",
    "galar",
    "hisui",
    "paldea",
    "origin",
    "therian",
    "incarnate",
    "wash",
    "heat",
    "frost",
    "fan",
    "mow",
    "attack",
    "defense",
    "speed",
    "normal",
    "sky",
    "black",
    "white",
    "resolute",
    "pirouette",
    "school",
    "sunshine",
    "midday",
    "midnight",
    "dusk",
    "crowned",
    "hero",
    "rapid-strike",
    "single-strike",
    "bloodmoon",
    "cornerstone",
    "wellspring",
    "hearthflame",
    "teal",
    "small",
    "large",
    "super",
}

FORM_ALIAS_TEMPLATES_JA = {
    "mega": "メガ{name}",
    "mega-x": "メガ{name}X",
    "mega-y": "メガ{name}Y",
    "mega-z": "メガ{name}Z",
    "gmax": "キョダイ{name}",
    "alola": "アローラ{name}",
    "galar": "ガラル{name}",
    "hisui": "ヒスイ{name}",
    "paldea": "パルデア{name}",
    "origin": "{name}(オリジン)",
    "therian": "{name}(れいじゅう)",
    "incarnate": "{name}(けしん)",
    "wash": "ウォッシュ{name}",
    "heat": "ヒート{name}",
    "frost": "フロスト{name}",
    "fan": "スピン{name}",
    "mow": "カット{name}",
    "attack": "{name}(アタック)",
    "defense": "{name}(ディフェンス)",
    "speed": "{name}(スピード)",
    "sky": "{name}(スカイ)",
    "black": "{name}(ブラック)",
    "white": "{name}(ホワイト)",
    "resolute": "{name}(かくご)",
    "pirouette": "{name}(ステップ)",
    "school": "{name}(むれたすがた)",
    "sunshine": "{name}(ポジフォルム)",
    "midday": "{name}(まひる)",
    "midnight": "{name}(まよなか)",
    "dusk": "{name}(たそがれ)",
    "crowned": "{name}(けんのおう)",
    "hero": "{name}(マイティ)",
    "rapid-strike": "{name}(れんげき)",
    "single-strike": "{name}(いちげき)",
    "bloodmoon": "{name}(アカツキ)",
    "cornerstone": "{name}(いしずえ)",
    "wellspring": "{name}(いどのめん)",
    "hearthflame": "{name}(かまどのめん)",
    "teal": "{name}(みどりのめん)",
    "small": "{name}(S)",
    "large": "{name}(L)",
    "super": "{name}(スーパーフォルム)",
    "male": "{name}(オス)",
    "female": "{name}(メス)",
}

FORM_ALIAS_TEMPLATES_EN = {
    "mega": "Mega {name}",
    "mega-x": "Mega {name} X",
    "mega-y": "Mega {name} Y",
    "mega-z": "Mega {name} Z",
    "gmax": "Gigantamax {name}",
    "alola": "Alolan {name}",
    "galar": "Galarian {name}",
    "hisui": "Hisuian {name}",
    "paldea": "Paldean {name}",
    "origin": "{name} Origin Forme",
    "therian": "{name} Therian Forme",
    "incarnate": "{name} Incarnate Forme",
    "wash": "Wash {name}",
    "heat": "Heat {name}",
    "frost": "Frost {name}",
    "fan": "Fan {name}",
    "mow": "Mow {name}",
    "attack": "{name} Attack Forme",
    "defense": "{name} Defense Forme",
    "speed": "{name} Speed Forme",
    "sky": "{name} Sky Forme",
    "black": "{name} Black",
    "white": "{name} White",
    "resolute": "{name} Resolute Form",
    "pirouette": "{name} Pirouette Form",
    "school": "{name} School Form",
    "sunshine": "{name} Sunshine Form",
    "midday": "{name} Midday Form",
    "midnight": "{name} Midnight Form",
    "dusk": "{name} Dusk Form",
    "crowned": "{name} Crowned",
    "hero": "{name} Hero Form",
    "rapid-strike": "{name} Rapid Strike Style",
    "single-strike": "{name} Single Strike Style",
    "bloodmoon": "Bloodmoon {name}",
    "cornerstone": "{name} Cornerstone Mask",
    "wellspring": "{name} Wellspring Mask",
    "hearthflame": "{name} Hearthflame Mask",
    "teal": "{name} Teal Mask",
    "small": "{name} Small Size",
    "large": "{name} Large Size",
    "super": "{name} Super Form",
    "male": "{name} Male",
    "female": "{name} Female",
}


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).strip().lower()
    text = text.replace("’", "'").replace("‐", "-")
    text = re.sub(r"[\s_\-/]+", "", text)
    text = re.sub(r"[^0-9a-zぁ-んァ-ヶ一-龠ー]+", "", text)
    return text


def hiragana_to_katakana(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    return "".join(chr(ord(ch) + 0x60) if "ぁ" <= ch <= "ゖ" else ch for ch in text)


def katakana_to_hiragana(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    return "".join(chr(ord(ch) - 0x60) if "ァ" <= ch <= "ヶ" else ch for ch in text)


def kana_text_variants(text: str) -> list[str]:
    variants = [
        unicodedata.normalize("NFKC", text or "").strip(),
        hiragana_to_katakana(text or "").strip(),
        katakana_to_hiragana(text or "").strip(),
    ]
    unique: list[str] = []
    seen: set[str] = set()
    for variant in variants:
        if not variant or variant in seen:
            continue
        seen.add(variant)
        unique.append(variant)
    return unique


def normalize_text_variants(text: str) -> list[str]:
    variants = [normalize_text(variant) for variant in kana_text_variants(text)]
    unique: list[str] = []
    seen: set[str] = set()
    for variant in variants:
        if not variant or variant in seen:
            continue
        seen.add(variant)
        unique.append(variant)
    return unique


def slugify_simple(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).strip().lower()
    text = text.replace("'", "").replace("’", "")
    text = re.sub(r"[^0-9a-z]+", "-", text)
    return text.strip("-") or "unknown"


def guess_species_and_form(slug: str) -> tuple[str, str]:
    slug = slug.strip().lower()
    if not slug:
        return "unknown", ""
    parts = slug.split("-")
    if len(parts) == 1:
        return slug, ""

    joined_tail = "-".join(parts[1:])
    if joined_tail in FORM_SUFFIXES:
        return parts[0], joined_tail

    for idx in range(1, len(parts)):
        species = "-".join(parts[:idx])
        form = "-".join(parts[idx:])
        if form in FORM_SUFFIXES:
            return species, form

    if "mega" in parts[1:]:
        mega_idx = parts.index("mega")
        return "-".join(parts[:mega_idx]), "-".join(parts[mega_idx:])

    return parts[0], "-".join(parts[1:])


def build_form_aliases(name_ja: str, name_en: str, form_slug: str) -> list[str]:
    form = (form_slug or "").strip().lower()
    if not form:
        return []

    aliases: list[str] = []
    template_ja = FORM_ALIAS_TEMPLATES_JA.get(form)
    if template_ja:
        aliases.append(template_ja.format(name=name_ja))

    template_en = FORM_ALIAS_TEMPLATES_EN.get(form)
    if template_en:
        aliases.append(template_en.format(name=name_en))

    generic_form = form.replace("-", " ").title()
    aliases.append(f"{name_en} {generic_form}")
    aliases.append(f"{name_ja}({form})")

    unique_aliases: list[str] = []
    seen: set[str] = set()
    for alias in aliases:
        normalized = normalize_text(alias)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        unique_aliases.append(alias)
    return unique_aliases
