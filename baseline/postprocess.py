"""Пост-обработка markdown-вывода Docling.

Исходный вывод расходится с GT-форматом по десятку систематических
признаков: уровень заголовков (GT использует ``###``, Docling — ``##``),
дефис вместо тире в ``Глава -``, watermark-метки (ЧЕРНОВИК/ОБРАЗЕЦ/DRAFT)
внутри ячеек и строк, padding в таблицах, case в alt-тексте картинок,
повторяющиеся подписи ``Рис. N``, рваные слова в ячейках
(``standardiz ation``).

Каждое расхождение чинится отдельной чистой функцией ``str → str``;
public entry point :func:`run` объединяет их в конвейер.

Правила выбирались по принципу «ложное срабатывание стоит дороже
пропущенного дефекта»: suffix-allowlist для table-cell-rejoin состоит
только из окончаний, которые не существуют как самостоятельные слова;
watermark-токены — только те, что встречались отдельными строками
≥ 30 раз в корпусном скане 100 документов.
"""

from __future__ import annotations

import re

# --- Токены и регулярки --------------------------------------------------

_WATERMARK_TOKENS = ("ЧЕРНОВИК", "ОБРАЗЕЦ", "DRAFT", "CONFIDENTIAL", "COPY")
_WATERMARK_LINE_RE = re.compile(
    rf"(?i)^\s*(?:{'|'.join(_WATERMARK_TOKENS)})\s*$"
)
_WATERMARK_INLINE_RE = re.compile(
    rf"(?i)(?<!\w)(?:{'|'.join(_WATERMARK_TOKENS)})(?!\w)"
)

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_TABLE_ROW_RE = re.compile(r"^\s*\|(.*)\|\s*$")
_TABLE_SEP_CELL_RE = re.compile(r"^:?-{3,}:?$")
_IMG_ALT_RE = re.compile(r"!\[Image\](\()")
_FIGURE_LINE_RE = re.compile(r"^\s*Рис\.\s*(\d+)(\.?)\s*(.*)$")
_GLAVA_DASH_RE = re.compile(r"^(Глава)\s+-\s+", re.UNICODE)
_NUMERIC_HEAD_RE = re.compile(r"^\d+\.\s+\S")
_HEAD_LOOKS_LIKE_NOISE_RE = re.compile(
    r"(?:\d[\s,.]*){3,}|руб\.|₽|\d+\s?%"
)

_HTML_ENTITIES = (
    ("&amp;", "&"),
    ("&quot;", '"'),
    ("&apos;", "'"),
    ("&#39;", "'"),
    ("&lt;", "<"),
    ("&gt;", ">"),
    ("&nbsp;", " "),
)

# Allowlist суффиксов, которых не бывает самостоятельными словами в
# русском/английском — только как окончания. Если встречаются после
# пробела в табличной ячейке, это почти наверняка слово, которое
# Docling разорвал на переносе колонки (``standardiz ation``).
_CELL_SUFFIXES = frozenset(
    {
        # Русские окончания существительных/прилагательных
        "ация", "ации", "ацию", "ацией", "аций",
        "ание", "ания", "ании", "анию", "анием",
        "ение", "ения", "ении", "ению", "ением",
        "итый", "итая", "итое", "итые", "итых", "итым", "итыми",
        "ство", "ством", "ствам", "ствах", "ству",
        "ный", "ная", "ное", "ные", "ных", "ным", "ными",
        "ский", "ская", "ское", "ские", "ских", "ским", "скими",
        "лый", "лая", "лое", "лые", "лых", "лым", "лыми",
        "нуть", "нутый",
        "ющий", "ющая", "ющее", "ющие", "ющих", "ющим",
        "щий", "щая", "щее", "щие", "щих", "щим",
        "ние", "ния", "нии", "нию", "нием", "ниях",
        "тие", "тия", "тии", "тием",
        "ция", "ции", "цию", "цией", "ций", "циях",
        "сия", "сии", "сию", "сией",
        "ник", "ника", "нику", "ником", "ники", "ников",
        "ница", "ницы", "нице", "ницу", "ницей",
        "ность", "ности", "ностью",
        "тель", "теля", "телю", "телем", "тели", "телей",
        "щик", "щика", "щику", "щиком",
        # Глагольные окончания
        "ться", "лся", "лась", "лись",
        "ется", "ются",
        # English productive suffixes
        "ation", "ations", "ization", "izations",
        "tion", "tions", "sion", "sions",
        "ness", "ment", "ments",
        "ible", "ogy", "ology", "ologies",
    }
)

# --- Проходы --------------------------------------------------------------


def decode_html_entities(text: str) -> str:
    """Заменить HTML-entities литералами.

    ``&amp;``/``&quot;``/``&lt;`` и т.п. в GT не встречаются; замена
    безусловная, первая в пайплайне.
    """
    for src, dst in _HTML_ENTITIES:
        text = text.replace(src, dst)
    return text


def strip_watermarks(text: str) -> str:
    """Удалить watermark-строки целиком и inline-вхождения.

    Standalone: строка, равная одному из watermark-токенов (case-insensitive),
    удаляется целиком, чтобы не оставлять пустой параграф.

    Inline: ``ОБРАЗЕЦ Рис. 1. …`` → ``Рис. 1. …``. Двойные пробелы,
    оставшиеся после удаления, схлопываются.
    """
    out_lines: list[str] = []
    for line in text.splitlines():
        if _WATERMARK_LINE_RE.match(line):
            continue
        line = _WATERMARK_INLINE_RE.sub("", line)
        line = re.sub(r"[ \t]{2,}", " ", line).rstrip()
        out_lines.append(line)
    return "\n".join(out_lines)


def normalize_image_alts(text: str) -> str:
    """``![Image](…)`` → ``![image](…)`` — case-синхронизация с GT."""
    return _IMG_ALT_RE.sub(r"![image]\1", text)


def _normalize_table_row(line: str) -> str:
    m = _TABLE_ROW_RE.match(line)
    if not m:
        return line
    cells = m.group(1).split("|")
    stripped = [re.sub(r"\s+", " ", c.strip()) for c in cells]
    if all(_TABLE_SEP_CELL_RE.match(c or "---") for c in stripped):
        stripped = ["---" for _ in stripped]
    return "| " + " | ".join(stripped) + " |"


def normalize_tables(text: str) -> str:
    """Снять padding в ячейках и нормировать разделитель в ``| --- |``."""
    return "\n".join(_normalize_table_row(line) for line in text.splitlines())


def _rejoin_cell(cell: str) -> str:
    tokens = cell.split(" ")
    if len(tokens) < 2:
        return cell
    out: list[str] = []
    for tok in tokens:
        if (
            out
            and tok.lower() in _CELL_SUFFIXES
            and out[-1]
            and out[-1][-1].isalpha()
        ):
            out[-1] = out[-1] + tok
        else:
            out.append(tok)
    return " ".join(out)


def rejoin_table_cell_suffixes(text: str) -> str:
    """Склеить ``standardiz ation → standardization`` внутри ячеек.

    Правило срабатывает только если второй токен — bare-суффикс из
    allowlist (окончания, которые не существуют отдельными словами).
    Применяется только к ``|``-префиксным строкам, разделители
    пропускаем. False-positive-риск ~нулевой.
    """
    out_lines: list[str] = []
    for line in text.splitlines():
        m = _TABLE_ROW_RE.match(line)
        if not m:
            out_lines.append(line)
            continue
        cells = [c.strip() for c in m.group(1).split("|")]
        if all(_TABLE_SEP_CELL_RE.match(c or "---") for c in cells):
            out_lines.append(line)
            continue
        out_lines.append(
            "| " + " | ".join(_rejoin_cell(c) for c in cells) + " |"
        )
    return "\n".join(out_lines)


def _looks_like_noise_heading(body: str) -> bool:
    if len(body) > 140:
        return True
    if _HEAD_LOOKS_LIKE_NOISE_RE.search(body):
        return True
    letters = sum(ch.isalpha() for ch in body)
    digits = sum(ch.isdigit() for ch in body)
    return digits > letters > 0


def normalize_headings(text: str) -> str:
    """Поднять уровни заголовков под формат GT и чистить em-dash.

    * ``##`` → ``###`` когда в документе нет ``###``/``####`` (gate-на-всякий-случай).
    * ``### N. Title`` (числовой подпункт) → ``####``.
    * ``Глава -`` → ``Глава —`` (em-dash, как в GT).
    * Строки, которые Docling размекал как заголовок, но фактически являются
      числовым мусором (``## 7435,85 руб 57068 …``), демотируются в параграф.
    """
    lines = text.splitlines()
    has_deeper = any(
        line.startswith("### ") or line.startswith("#### ") for line in lines
    )
    bump = not has_deeper

    out: list[str] = []
    for line in lines:
        m = _HEADING_RE.match(line)
        if not m:
            out.append(line)
            continue
        hashes, body = m.group(1), m.group(2).strip()
        body = _GLAVA_DASH_RE.sub("Глава — ", body)

        if _looks_like_noise_heading(body):
            out.append(body)
            continue

        level = len(hashes)
        if bump and level <= 2:
            level += 1
        if level == 3 and _NUMERIC_HEAD_RE.match(body):
            level = 4
        out.append("#" * level + " " + body)
    return "\n".join(out)


def dedupe_figure_captions(text: str) -> str:
    """Оставить одну подпись ``Рис. N`` на документ.

    Docling иногда выдаёт garbled OCR-подпись и сразу следом чистую:
    ``Рис. 3 Госполь…`` → ``Рис. 3. Господь…``. Правило оставляет одну
    на номер: если у одной есть точка после номера (``Рис. 3.``), а у
    другой нет, предпочитает с точкой; при равенстве — длиннее.
    """
    lines = text.splitlines()
    out: list[str] = []
    seen: dict[int, int] = {}

    for line in lines:
        m = _FIGURE_LINE_RE.match(line)
        if not m:
            out.append(line)
            continue
        num = int(m.group(1))
        has_period = m.group(2) == "."
        body = m.group(3).strip()
        canonical = f"Рис. {num}. {body}".rstrip()

        prev_idx = seen.get(num)
        if prev_idx is not None:
            prev = out[prev_idx]
            prev_has_period = bool(re.match(rf"^Рис\. {num}\. ", prev))
            prefer_new = (has_period and not prev_has_period) or (
                has_period == prev_has_period and len(canonical) > len(prev)
            )
            if prefer_new:
                out[prev_idx] = canonical
            continue

        out.append(canonical)
        seen[num] = len(out) - 1
    return "\n".join(out)


def collapse_blank_lines(text: str) -> str:
    """Схлопнуть прогоны из > 2 пустых строк (Docling иногда выдаёт 4–5)."""
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"


# --- Пайплайн -------------------------------------------------------------

_PIPELINE = (
    decode_html_entities,
    strip_watermarks,
    normalize_image_alts,
    normalize_tables,
    rejoin_table_cell_suffixes,
    normalize_headings,
    dedupe_figure_captions,
    collapse_blank_lines,
)


def run(text: str) -> str:
    """Применить весь пайплайн и вернуть очищенный markdown."""
    for step in _PIPELINE:
        text = step(text)
    return text
