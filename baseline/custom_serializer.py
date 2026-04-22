"""Опциональный Docling-serializer для таблиц с multi-row заголовками.

.. note:: По умолчанию пайплайн не использует этот модуль — включение
    требует ручной правки :func:`baseline.docling_baseline.convert_pdf`
    (см. docs/ARCHITECTURE.md). Оставлен как готовый артефакт под wave
    улучшений.

**Зачем.** Дефолтный ``MarkdownTableSerializer`` Docling рендерит
таблицы через ``tabulate`` и считает header'ом только строку 0. Если
в PDF заголовок таблицы двухуровневый (тип контента
``table_multilevel_header``), родительский header молча теряется. GT
формат хранит такие случаи склеенными через ``_``:
``human public health_Q4α``.

**Что делает.** Подкласс ``MarkdownTableSerializer``, который:

* идёт по ``item.data.grid`` (2D-матрица, где merged-ячейки уже
  реплицированы Docling'ом);
* находит в верхней части непрерывный блок строк с
  ``column_header=True``;
* склеивает их поколоночно через ``_``, дедуплицируя подряд идущие
  одинаковые части (parent с ``row_span > 1`` попадает в результат
  один раз);
* эмитит markdown-таблицу без padding.

**Проверено** на синтетических таблицах (см. ``docs/TESTING.md``):

* 2-rowspan parent → ``parent_a | parent_b | parent_c``;
* col-spanning parent (``row_span=1, col_span=2``) → репликация через
  grid + dedup через underscore-merge;
* merged-ячейки в body — реплицируются во все покрытые позиции
  (это даёт Docling grid, мы ничего не делаем).

**Как включить.** В ``docling_baseline.convert_pdf`` заменить
``doc.save_as_markdown(...)`` на использование
``MarkdownDocSerializer`` с ``table_serializer=UnderscoreHeaderTableSerializer()``
и ``escape_underscores=False`` (чтобы ``_`` в header'ах не экранировались).
Пример — в ``docs/ARCHITECTURE.md``.
"""

from __future__ import annotations

from typing import Any

from typing_extensions import override

from docling_core.transforms.serializer.base import (
    BaseDocSerializer,
    SerializationResult,
)
from docling_core.transforms.serializer.common import create_ser_result
from docling_core.transforms.serializer.markdown import (
    MarkdownParams,
    MarkdownTableSerializer,
)
from docling_core.types.doc import DoclingDocument, TableItem
from docling_core.types.doc.document import RichTableCell


def _cell_to_text(
    cell: Any,
    *,
    doc: DoclingDocument,
    doc_serializer: BaseDocSerializer,
    kwargs: dict[str, Any],
) -> str:
    """Строку-ячейку с экранированием pipe-символа и переноса строки."""
    if isinstance(cell, RichTableCell):
        ref_item = cell.ref.resolve(doc=doc)
        inner_kwargs = {**kwargs, "_nested_in_table": True}
        raw = doc_serializer.serialize(item=ref_item, **inner_kwargs).text
    else:
        raw = cell.text or ""
    return raw.replace("\n", " ").replace("|", "&#124;").strip()


def _merge_header_block(header_rows: list[list[str]]) -> list[str]:
    """Свернуть N header-строк в одну ``parent_child``-строку поколоночно.

    Подряд идущие одинаковые куски дедуплицируются, чтобы parent с
    ``row_span=2`` попадал в результат один раз. Пустые части
    отбрасываются — отсутствующий дед не должен давать ведущий
    underscore.
    """
    if not header_rows:
        return []
    n_cols = len(header_rows[0])
    merged: list[str] = []
    for c in range(n_cols):
        parts = [row[c] for row in header_rows]
        dedup: list[str] = []
        for p in parts:
            if p and (not dedup or dedup[-1] != p):
                dedup.append(p)
        merged.append("_".join(dedup))
    return merged


class UnderscoreHeaderTableSerializer(MarkdownTableSerializer):
    """Serializer: multi-row заголовки → один ряд ``parent_child``."""

    @override
    def serialize(
        self,
        *,
        item: TableItem,
        doc_serializer: BaseDocSerializer,
        doc: DoclingDocument,
        **kwargs: Any,
    ) -> SerializationResult:
        # Таблицы внутри других таблиц — для multi-row это всё равно
        # редкий артефакт; полагаемся на поведение дефолта.
        if kwargs.get("_nested_in_table"):
            return super().serialize(
                item=item, doc_serializer=doc_serializer, doc=doc, **kwargs
            )

        params = MarkdownParams(**kwargs)
        res_parts: list[SerializationResult] = []

        cap_res = doc_serializer.serialize_captions(item=item, **kwargs)
        if cap_res.text:
            res_parts.append(cap_res)

        if item.self_ref in doc_serializer.get_excluded_refs(**kwargs):
            text_res = "\n\n".join(r.text for r in res_parts if r.text)
            return create_ser_result(text=text_res, span_source=res_parts)

        grid = item.data.grid
        n_rows = len(grid)
        n_cols = len(grid[0]) if n_rows else 0
        if n_rows == 0 or n_cols == 0:
            text_res = "\n\n".join(r.text for r in res_parts if r.text)
            return create_ser_result(text=text_res, span_source=res_parts)

        rendered: list[list[str]] = [
            [
                _cell_to_text(
                    cell, doc=doc, doc_serializer=doc_serializer, kwargs=kwargs
                )
                for cell in row
            ]
            for row in grid
        ]

        # Верхний непрерывный блок строк, помеченных column_header=True.
        header_end = 0
        for r in range(n_rows):
            if any(c.column_header for c in grid[r]):
                header_end = r + 1
            else:
                break
        # Markdown-таблицы всегда рисуют header-строку — если источник
        # ни одну не разметил, используем row 0, чтобы результат
        # визуально не ломал дефолт.
        if header_end == 0:
            header_end = 1

        if header_end > 1:
            header_cells = _merge_header_block(rendered[:header_end])
        else:
            header_cells = rendered[0][:]

        body_rows = rendered[header_end:]

        lines: list[str] = []
        lines.append("| " + " | ".join(header_cells) + " |")
        lines.append("| " + " | ".join(["---"] * n_cols) + " |")
        for row in body_rows:
            lines.append("| " + " | ".join(row) + " |")

        table_text = "\n".join(lines)
        _ = params  # reserved для будущих параметров
        res_parts.append(create_ser_result(text=table_text, span_source=item))

        text_res = "\n\n".join(r.text for r in res_parts if r.text)
        return create_ser_result(text=text_res, span_source=res_parts)
