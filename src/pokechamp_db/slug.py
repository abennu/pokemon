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

ROMAJI_BASE = {
    "ア": "a",
    "イ": "i",
    "ウ": "u",
    "エ": "e",
    "オ": "o",
    "カ": "ka",
    "キ": "ki",
    "ク": "ku",
    "ケ": "ke",
    "コ": "ko",
    "ガ": "ga",
    "ギ": "gi",
    "グ": "gu",
    "ゲ": "ge",
    "ゴ": "go",
    "サ": "sa",
    "シ": "shi",
    "ス": "su",
    "セ": "se",
    "ソ": "so",
    "ザ": "za",
    "ジ": "ji",
    "ズ": "zu",
    "ゼ": "ze",
    "ゾ": "zo",
    "タ": "ta",
    "チ": "chi",
    "ツ": "tsu",
    "テ": "te",
    "ト": "to",
    "ダ": "da",
    "ヂ": "ji",
    "ヅ": "zu",
    "デ": "de",
    "ド": "do",
    "ナ": "na",
    "ニ": "ni",
    "ヌ": "nu",
    "ネ": "ne",
    "ノ": "no",
    "ハ": "ha",
    "ヒ": "hi",
    "フ": "fu",
    "ヘ": "he",
    "ホ": "ho",
    "バ": "ba",
    "ビ": "bi",
    "ブ": "bu",
    "ベ": "be",
    "ボ": "bo",
    "パ": "pa",
    "ピ": "pi",
    "プ": "pu",
    "ペ": "pe",
    "ポ": "po",
    "マ": "ma",
    "ミ": "mi",
    "ム": "mu",
    "メ": "me",
    "モ": "mo",
    "ヤ": "ya",
    "ユ": "yu",
    "ヨ": "yo",
    "ラ": "ra",
    "リ": "ri",
    "ル": "ru",
    "レ": "re",
    "ロ": "ro",
    "ワ": "wa",
    "ヰ": "wi",
    "ヱ": "we",
    "ヲ": "wo",
    "ン": "n",
    "ヴ": "vu",
    "ァ": "a",
    "ィ": "i",
    "ゥ": "u",
    "ェ": "e",
    "ォ": "o",
    "ャ": "ya",
    "ュ": "yu",
    "ョ": "yo",
    "ヮ": "wa",
}

ROMAJI_DIGRAPHS = {
    "イェ": "ye",
    "ウァ": "wa",
    "ウィ": "wi",
    "ウェ": "we",
    "ウォ": "wo",
    "ヴァ": "va",
    "ヴィ": "vi",
    "ヴェ": "ve",
    "ヴォ": "vo",
    "ヴュ": "vyu",
    "キァ": "kya",
    "キィ": "kyi",
    "キュ": "kyu",
    "キェ": "kye",
    "キョ": "kyo",
    "キャ": "kya",
    "ギァ": "gya",
    "ギィ": "gyi",
    "ギュ": "gyu",
    "ギェ": "gye",
    "ギョ": "gyo",
    "ギャ": "gya",
    "シァ": "sha",
    "シィ": "syi",
    "シュ": "shu",
    "シェ": "she",
    "ショ": "sho",
    "シャ": "sha",
    "ジァ": "ja",
    "ジィ": "jyi",
    "ジュ": "ju",
    "ジェ": "je",
    "ジョ": "jo",
    "ジャ": "ja",
    "チァ": "cha",
    "チィ": "tyi",
    "チュ": "chu",
    "チェ": "che",
    "チョ": "cho",
    "チャ": "cha",
    "ツァ": "tsa",
    "ツィ": "tsi",
    "ツェ": "tse",
    "ツォ": "tso",
    "ティ": "ti",
    "テュ": "tyu",
    "ディ": "di",
    "デュ": "dyu",
    "トゥ": "tu",
    "ドゥ": "du",
    "ニャ": "nya",
    "ニュ": "nyu",
    "ニェ": "nye",
    "ニョ": "nyo",
    "ヒャ": "hya",
    "ヒュ": "hyu",
    "ヒェ": "hye",
    "ヒョ": "hyo",
    "ビャ": "bya",
    "ビュ": "byu",
    "ビェ": "bye",
    "ビョ": "byo",
    "ピャ": "pya",
    "ピュ": "pyu",
    "ピェ": "pye",
    "ピョ": "pyo",
    "ファ": "fa",
    "フィ": "fi",
    "フュ": "fyu",
    "フェ": "fe",
    "フォ": "fo",
    "ミャ": "mya",
    "ミュ": "myu",
    "ミェ": "mye",
    "ミョ": "myo",
    "リャ": "rya",
    "リュ": "ryu",
    "リェ": "rye",
    "リョ": "ryo",
}

ROMAJI_VOWELS = frozenset("aeiou")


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


def _last_romaji_vowel(text: str) -> str:
    for ch in reversed(text):
        if ch in ROMAJI_VOWELS:
            return ch
    return ""


def _sokuon_prefix(next_romaji: str) -> str:
    if not next_romaji:
        return ""
    if next_romaji.startswith(("ch", "ts")):
        return "t"
    first = next_romaji[0]
    return first if first not in ROMAJI_VOWELS and first != "n" else ""


def _romaji_for_next_kana(text: str, index: int) -> tuple[str, int]:
    pair = text[index : index + 2]
    if pair in ROMAJI_DIGRAPHS:
        return ROMAJI_DIGRAPHS[pair], 2
    char = text[index]
    return ROMAJI_BASE.get(char, char), 1


def kana_to_romaji(text: str, *, keep_long_vowels: bool = True) -> str:
    text = hiragana_to_katakana(text or "")
    output: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char == "ー":
            if keep_long_vowels:
                output.append(_last_romaji_vowel("".join(output)))
            index += 1
            continue
        if char == "ッ":
            next_romaji, _ = _romaji_for_next_kana(text, index + 1) if index + 1 < len(text) else ("", 1)
            output.append(_sokuon_prefix(next_romaji))
            index += 1
            continue

        romaji, consumed = _romaji_for_next_kana(text, index)
        output.append(romaji)
        index += consumed

    return normalize_text("".join(output))


def _kana_to_romaji_long_vowel_variants(text: str) -> list[str]:
    text = hiragana_to_katakana(text or "")
    states = [""]
    index = 0
    while index < len(text):
        char = text[index]
        if char == "ー":
            next_states: list[str] = []
            for state in states:
                next_states.append(state)
                vowel = _last_romaji_vowel(state)
                if vowel:
                    next_states.append(f"{state}{vowel}")
            states = next_states
            index += 1
            continue
        if char == "ッ":
            next_romaji, _ = _romaji_for_next_kana(text, index + 1) if index + 1 < len(text) else ("", 1)
            romaji = _sokuon_prefix(next_romaji)
            consumed = 1
        else:
            romaji, consumed = _romaji_for_next_kana(text, index)
        states = [f"{state}{romaji}" for state in states]
        index += consumed
    return [normalize_text(state) for state in states]


def romaji_text_variants(text: str) -> list[str]:
    variants = [
        kana_to_romaji(text, keep_long_vowels=True),
        kana_to_romaji(text, keep_long_vowels=False),
        *_kana_to_romaji_long_vowel_variants(text),
    ]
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
